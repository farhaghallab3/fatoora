"""Real onboarding against ZATCA's developer-portal sandbox. Skipped by default.

    pytest -m zatca_live -s

Needs network access to gw-fatoora.zatca.gov.sa. Prints ZATCA's responses with secrets redacted.
"""
import base64
import json

import pytest
from django.conf import settings

from einvoicing.models import EGSUnit, Invoice, OnboardingLog
from einvoicing.services import onboarding
from einvoicing.services import create_invoice
from einvoicing.services import signing as signing_service
from einvoicing.services.signing import sign_and_store
from einvoicing.zatca import signing as zatca_signing

pytestmark = [pytest.mark.zatca_live, pytest.mark.django_db(transaction=True)]


def _dump(unit, step):
    for log in OnboardingLog.objects.filter(egs_unit=unit, step=step).order_by("created_at", "id"):
        label = (log.request_summary or {}).get("document", "")
        print(f"\n[{step}] {label} -> HTTP {log.response_status_code}  success={log.success}")
        print(json.dumps(log.response_body, indent=2, ensure_ascii=False))


@pytest.fixture
def sandbox_unit(make_org):
    org = make_org(
        name="Fatoora Connect Sandbox Test",
        vat_number="399999999900003",  # ZATCA's sandbox test VAT number
        environment="sandbox",
        industry="Supply activities",
    )
    return EGSUnit.objects.create(organization=org, name="Riyadh Branch")


def test_live_sandbox_compliance_csid(sandbox_unit):
    unit = onboarding.generate_csr(sandbox_unit)
    try:
        unit = onboarding.obtain_compliance_csid(unit, settings.ZATCA_SANDBOX_OTP)
    finally:
        _dump(unit, "compliance_csid")

    assert unit.onboarding_status == "compliance_csid"
    assert unit.compliance_request_id
    assert unit.compliance_csid_token and unit.compliance_csid_secret
    info = onboarding.certificate_info(unit)
    print("Certificate:", json.dumps(info, default=str, indent=2))
    assert info["expires_at"] is not None


def test_live_full_onboarding_and_signing(sandbox_unit, simplified_payload, standard_payload):
    """CSR -> compliance CSID -> compliance checks -> production CSID -> sign real invoices."""
    unit = onboarding.generate_csr(sandbox_unit)
    unit = onboarding.obtain_compliance_csid(unit, settings.ZATCA_SANDBOX_OTP)
    try:
        outcome = onboarding.run_compliance_checks(unit)
    except onboarding.OnboardingError as exc:
        _dump(unit, "compliance_check")
        print(json.dumps(exc.payload, indent=2, ensure_ascii=False))
        raise
    _dump(unit, "compliance_check")
    assert outcome["passed"]

    unit = onboarding.obtain_production_csid(unit)
    _dump(unit, "production_csid")
    assert unit.onboarding_status == "production_csid" and unit.onboarded_at

    key_matches = {}
    for use in ("compliance", "production"):
        material = zatca_signing.material_for(unit, use=use)
        ours = material.private_key.public_key().public_numbers()
        theirs = material.certificate.public_key().public_numbers()
        key_matches[use] = ours == theirs
        print(f"{use} certificate: serial {material.certificate.serial_number}, matches our key: {key_matches[use]}")

    # The unit's own chain was not used by the compliance samples.
    unit.refresh_from_db()
    assert unit.icv_counter == 0

    # Real invoices are signed with the production certificate and chained.
    from einvoicing.serializers import InvoiceCreateSerializer

    org = unit.organization
    for payload in (simplified_payload, standard_payload):
        serializer = InvoiceCreateSerializer(data=payload, context={"organization": org})
        assert serializer.is_valid(), serializer.errors
        invoice, _ = create_invoice(org, serializer.validated_data, raw_payload=payload)
        invoice = sign_and_store(invoice)
        checks = zatca_signing.verify_signed_xml(invoice.xml_signed)
        print(f"\nSigned {invoice.invoice_type} invoice ICV={invoice.icv}: {checks}")
        # NOTE: the developer-portal sandbox issues a production certificate that is NOT bound to our CSR key
        # (observed live), so the ECDSA signature can only verify when the certificate matches our key.
        assert checks["invoice_hash_ok"] and checks["signed_properties_ok"] and checks["certificate_digest_ok"]
        if key_matches["production"]:
            assert checks["signature_ok"]
    unit.refresh_from_db()
    assert unit.icv_counter == 2
    assert Invoice.objects.filter(status="signed").count() == 2


def test_live_negative_controls(sandbox_unit):
    """Proves the sandbox really validates hash/signature: tampered documents must be rejected."""
    import base64

    from einvoicing.zatca import samples
    from einvoicing.zatca.client import ZatcaClient
    from einvoicing.zatca.xml_builder import build_invoice_xml

    unit = onboarding.generate_csr(sandbox_unit)
    unit = onboarding.obtain_compliance_csid(unit, settings.ZATCA_SANDBOX_OTP)
    material = zatca_signing.material_for(unit, use="compliance")
    client = ZatcaClient(unit.organization)

    def send(xml, invoice_hash, uuid):
        result = client.compliance_check_invoice(
            unit.compliance_csid_token,
            unit.compliance_csid_secret,
            invoice_hash=invoice_hash,
            uuid=uuid,
            invoice_b64=base64.b64encode(xml.encode()).decode(),
        )
        print(f"  -> {result.status}: errors={[e.get('code') for e in result.errors]} warnings={[w.get('code') for w in result.warnings]}")
        return result

    for label in ("simplified_invoice", "standard_invoice"):
        sample = next(s for s in samples.build_samples(unit) if s.label == label).invoice
        sample.icv, sample.pih = 1, samples.initial_chain()[1]
        signed, invoice_hash, signature = zatca_signing.sign_invoice(build_invoice_xml(sample), material)
        signed = zatca_signing.embed_qr(signed, zatca_signing.build_qr(sample, invoice_hash, signature, material))
        uuid = str(sample.uuid)

        print(f"\n{label}: untouched")
        assert send(signed, invoice_hash, uuid).passed

        print(f"{label}: wrong invoiceHash in the request")
        assert not send(signed, "A" * 43 + "=", uuid).passed

        print(f"{label}: amount changed after signing")
        tampered = signed.replace("<cbc:PayableAmount currencyID=\"SAR\">230.00", "<cbc:PayableAmount currencyID=\"SAR\">231.00")
        assert tampered != signed
        assert not send(tampered, invoice_hash, uuid).passed

        print(f"{label}: signature replaced by another valid-looking signature")
        other = zatca_signing.ecdsa_sign_hash(material.private_key, base64.b64encode(b"x" * 32).decode())
        forged = signed.replace(signature, other)
        assert forged != signed
        send(forged, invoice_hash, uuid)

    print("\nstandard_invoice: QR left empty (is the QR needed on standard invoices?)")
    sample = next(s for s in samples.build_samples(unit) if s.label == "standard_invoice").invoice
    sample.icv, sample.pih = 1, samples.initial_chain()[1]
    signed, invoice_hash, _ = zatca_signing.sign_invoice(build_invoice_xml(sample), material)
    send(signed, invoice_hash, str(sample.uuid))


# --- Phase 4: clearance and reporting against the sandbox ------------------------------------------------


def _onboarded_sandbox_unit(org, egs_unit):
    """Onboard the fixture organization's EGS unit against the sandbox (using ZATCA's sandbox test VAT number),
    so that `make_invoice` creates invoices for exactly this unit."""
    org.name, org.vat_number, org.environment, org.industry = "Fatoora Connect Sandbox Test", "399999999900003", "sandbox", "Supply activities"
    org.save()
    unit = onboarding.generate_csr(egs_unit)
    unit = onboarding.obtain_compliance_csid(unit, settings.ZATCA_SANDBOX_OTP)
    onboarding.run_compliance_checks(unit)
    return onboarding.obtain_production_csid(unit)


def _show(label, response):
    """Print one raw ZATCA answer (the cleared XML shortened, secrets are never in the body)."""
    body = response.call.response_body if response.call else None
    print(f"\n##### {label}\nHTTP {response.http_status}  outcome={response.outcome}  status={response.status!r}  "
          f"reportingStatus={response.reporting_status!r} clearanceStatus={response.clearance_status!r}")
    print(json.dumps(body, indent=1, ensure_ascii=False)[:2500])


def _last_submission(invoice):
    row = invoice.submissions.order_by("-attempt_number").first()
    print(f"   Submission #{row.attempt_number} {row.endpoint}: outcome={row.outcome} http={row.response_status_code} "
          f"validation={row.validation_status!r}")
    return row


def test_live_report_simplified_and_clear_standard(org, egs_unit, make_invoice, simplified_payload, standard_payload, monkeypatch):
    """Sign + report a simplified invoice, sign + clear a standard invoice, through the real service code."""
    from einvoicing.services import submission

    monkeypatch.setattr(submission, "schedule_submission", lambda *a, **k: None)  # no broker here: we call the service
    standard_payload["buyer"]["vat_number"] = "399999999800003"  # the buyer VAT must differ from the seller VAT
    unit = _onboarded_sandbox_unit(org, egs_unit)

    simplified = signing_service.sign_and_store(make_invoice(simplified_payload), submit=True)
    result = submission.submit_invoice(simplified.pk)
    simplified.refresh_from_db()
    print("\nsimplified ->", result, simplified.status, simplified.zatca_status)
    _last_submission(simplified)
    assert result["result"] == "reported" and simplified.status == "reported"

    standard = signing_service.sign_and_store(make_invoice(standard_payload), submit=True)
    signed_xml = standard.xml_signed
    result = submission.submit_invoice(standard.pk)
    standard.refresh_from_db()
    print("standard ->", result, standard.status, standard.zatca_status)
    _last_submission(standard)
    assert result["result"] == "cleared" and standard.status == "cleared"
    assert standard.cleared_xml and standard.cleared_qr_code
    print("ZATCA QR from cleared XML:", standard.cleared_qr_code[:60], "...  (ours:", standard.qr_code[:30], "...)")
    print("cleared XML size:", len(standard.cleared_xml), "chars; ours:", len(signed_xml))
    assert standard.xml_signed == signed_xml  # our signed XML is never replaced


def test_live_duplicate_submissions_are_recorded_as_success(org, egs_unit, make_invoice, simplified_payload, standard_payload, monkeypatch):
    """Send the same invoice twice and print what ZATCA answers; the service must end in cleared / reported."""
    from einvoicing.models import Invoice
    from einvoicing.services import submission

    monkeypatch.setattr(submission, "schedule_submission", lambda *a, **k: None)
    standard_payload["buyer"]["vat_number"] = "399999999800003"  # the buyer VAT must differ from the seller VAT
    unit = _onboarded_sandbox_unit(org, egs_unit)

    for kind, payload, done in (("simplified", simplified_payload, "reported"), ("standard", standard_payload, "cleared")):
        invoice = signing_service.sign_and_store(make_invoice(payload), submit=True)
        first = submission.submit_invoice(invoice.pk)
        invoice.refresh_from_db()
        assert invoice.status == done, first
        cleared_before = invoice.cleared_xml

        # The same signed payload again, straight at ZATCA (raw client answer):
        from einvoicing.zatca.client import ZatcaClient

        client = ZatcaClient(unit.organization)
        send = client.clear_invoice if kind == "standard" else client.report_invoice
        raw = send(unit.production_csid_token, unit.production_csid_secret, invoice_hash=invoice.invoice_hash, uuid=str(invoice.uuid),
                   invoice_b64=base64.b64encode(invoice.xml_signed.encode()).decode())
        _show(f"{kind}: SAME invoice sent a second time (raw)", raw)
        assert raw.outcome in ("accepted", "duplicate"), "ZATCA's answer to a repeated invoice must be understood as success"

        # And through the service, as a retry after a lost response would do:
        Invoice.objects.filter(pk=invoice.pk).update(status="submitting")
        again = submission.submit_invoice(invoice.pk)
        invoice.refresh_from_db()
        print(f"{kind}: service retry ->", again, "| status", invoice.status, "| duplicate flag", invoice.accepted_as_duplicate,
              "| cleared_xml kept:", bool(invoice.cleared_xml) and invoice.cleared_xml == cleared_before)
        _last_submission(invoice)
        assert invoice.status == done


def test_live_status_matrix(org, egs_unit, make_invoice, simplified_payload, standard_payload, monkeypatch):
    """Observation only: what ZATCA answers to wrong endpoints, bad credentials and tampered payloads."""
    from einvoicing.zatca.client import ZatcaClient

    standard_payload["buyer"]["vat_number"] = "399999999800003"  # the buyer VAT must differ from the seller VAT
    unit = _onboarded_sandbox_unit(org, egs_unit)
    client = ZatcaClient(unit.organization)
    token, secret = unit.production_csid_token, unit.production_csid_secret
    simp = [signing_service.sign_and_store(make_invoice(simplified_payload)) for _ in range(3)]
    std = [signing_service.sign_and_store(make_invoice(standard_payload)) for _ in range(2)]

    def b64(invoice):
        return base64.b64encode(invoice.xml_signed.encode()).decode()

    _show("simplified via the CLEARANCE endpoint", client.clear_invoice(token, secret, invoice_hash=simp[0].invoice_hash, uuid=str(simp[0].uuid), invoice_b64=b64(simp[0])))
    _show("standard via the REPORTING endpoint", client.report_invoice(token, secret, invoice_hash=std[0].invoice_hash, uuid=str(std[0].uuid), invoice_b64=b64(std[0])))
    _show("bad credentials", client.report_invoice("bad", "bad", invoice_hash=simp[1].invoice_hash, uuid=str(simp[1].uuid), invoice_b64=b64(simp[1])))
    _show("compliance CSID credentials on the reporting endpoint", client.report_invoice(unit.compliance_csid_token, unit.compliance_csid_secret, invoice_hash=simp[1].invoice_hash, uuid=str(simp[1].uuid), invoice_b64=b64(simp[1])))
    _show("wrong invoiceHash", client.report_invoice(token, secret, invoice_hash="A" * 43 + "=", uuid=str(simp[2].uuid), invoice_b64=b64(simp[2])))
    _show("uuid of one invoice with the XML of another", client.report_invoice(token, secret, invoice_hash=simp[2].invoice_hash, uuid=str(simp[1].uuid), invoice_b64=b64(simp[2])))
