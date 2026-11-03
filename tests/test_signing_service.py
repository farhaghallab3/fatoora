"""sign_and_store: ICV/PIH chain, atomicity, no re-signing, concurrency, and the signing API."""
import threading

import pytest
from django.db import connection

from einvoicing.constants import INITIAL_PIH
from einvoicing.models import EGSUnit, Invoice
from einvoicing.services import signing as signing_service
from einvoicing.zatca import signing as zs

from .conftest import api_key_client, jwt_client

pytestmark = pytest.mark.django_db


# --- Chain -------------------------------------------------------------------------------------


def test_three_invoices_form_a_chain(onboarded_unit, make_invoice, simplified_payload):
    signed = [signing_service.sign_and_store(make_invoice(simplified_payload)) for _ in range(3)]
    assert [i.icv for i in signed] == [1, 2, 3]
    assert signed[0].pih == INITIAL_PIH
    assert signed[1].pih == signed[0].invoice_hash
    assert signed[2].pih == signed[1].invoice_hash
    assert len({i.invoice_hash for i in signed}) == 3
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 3
    assert onboarded_unit.last_invoice_hash == signed[2].invoice_hash


def test_signed_invoice_has_everything_stored(onboarded_unit, make_invoice, simplified_payload):
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    fresh = Invoice.objects.get(pk=invoice.pk)
    assert fresh.status == "signed"
    assert fresh.xml_unsigned and fresh.xml_signed and fresh.qr_code and fresh.invoice_hash
    assert fresh.xml_unsigned != fresh.xml_signed
    assert f"<cbc:UUID>{fresh.icv}</cbc:UUID>" in fresh.xml_signed
    assert fresh.pih in fresh.xml_signed
    assert fresh.qr_code in fresh.xml_signed
    assert zs.compute_invoice_hash(fresh.xml_signed) == fresh.invoice_hash
    assert all(v for k, v in zs.verify_signed_xml(fresh.xml_signed).items() if k.endswith("_ok"))


def test_signed_with_production_certificate_not_compliance(onboarded_unit, make_invoice, simplified_payload):
    from .zatca_helpers import issue_token

    # Give the compliance CSID a different certificate; the production one must be used.
    onboarded_unit.compliance_csid_token = issue_token(onboarded_unit.csr)
    onboarded_unit.save()
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    production_cert = zs.material_for(onboarded_unit, use="production").certificate_b64
    assert production_cert in invoice.xml_signed
    assert zs.material_for(onboarded_unit, use="compliance").certificate_b64 not in invoice.xml_signed


def test_chain_is_per_unit(org, onboarded_unit, make_invoice, simplified_payload):
    first, second = make_invoice(simplified_payload), make_invoice(simplified_payload)
    other = EGSUnit.objects.create(organization=org, name="Second POS")
    other.production_csid_token = onboarded_unit.production_csid_token
    other.private_key = onboarded_unit.private_key
    other.onboarding_status = "production_csid"
    other.onboarded_at = onboarded_unit.onboarded_at
    other.save()
    second.egs_unit = other
    second.save()
    first, second = signing_service.sign_and_store(first), signing_service.sign_and_store(second)
    assert (first.icv, second.icv) == (1, 1)
    assert second.pih == INITIAL_PIH


# --- Atomicity -----------------------------------------------------------------------------------


def test_failure_in_the_middle_does_not_consume_a_number(onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    first = signing_service.sign_and_store(make_invoice(simplified_payload))
    second = make_invoice(simplified_payload)

    real = zs.sign_invoice
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise zs.SigningError("boom")
        return real(*args, **kwargs)

    monkeypatch.setattr(zs, "sign_invoice", flaky)
    with pytest.raises(signing_service.SigningServiceError) as info:
        signing_service.sign_and_store(second)
    assert info.value.code == "signing_failed"

    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 1
    assert onboarded_unit.last_invoice_hash == first.invoice_hash
    second.refresh_from_db()
    assert second.status == "validated" and second.icv is None and not second.xml_signed and not second.pih

    third = signing_service.sign_and_store(second)  # retry gets the number the failure did not consume
    assert third.icv == 2 and third.pih == first.invoice_hash


def test_failure_after_chain_reservation_in_qr_step_rolls_back(onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    invoice = make_invoice(simplified_payload)
    monkeypatch.setattr(zs, "build_qr", lambda *a, **k: (_ for _ in ()).throw(zs.SigningError("qr")))
    with pytest.raises(signing_service.SigningServiceError):
        signing_service.sign_and_store(invoice)
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 0 and onboarded_unit.last_invoice_hash == INITIAL_PIH


def test_xml_build_error_rolls_back(onboarded_unit, make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    Invoice.objects.filter(pk=invoice.pk).update(currency="USD")
    with pytest.raises(signing_service.SigningServiceError) as info:
        signing_service.sign_and_store(invoice)
    assert info.value.code == "xml_build_failed" and info.value.http_status == 422
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 0


# --- Never re-sign ---------------------------------------------------------------------------------


def test_signed_invoice_is_never_signed_again(onboarded_unit, make_invoice, simplified_payload, monkeypatch):
    first = signing_service.sign_and_store(make_invoice(simplified_payload))
    original = (first.icv, first.pih, first.invoice_hash, first.xml_signed, first.qr_code)

    def forbidden(*args, **kwargs):
        raise AssertionError("must not sign again")

    monkeypatch.setattr(zs, "sign_invoice", forbidden)
    again = signing_service.sign_and_store(first)
    stale = signing_service.sign_and_store(Invoice.objects.get(pk=first.pk))
    for result in (again, stale):
        assert (result.icv, result.pih, result.invoice_hash, result.xml_signed, result.qr_code) == original
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 1


def test_already_signed_returned_even_if_unit_was_deactivated(onboarded_unit, make_invoice, simplified_payload):
    invoice = signing_service.sign_and_store(make_invoice(simplified_payload))
    EGSUnit.objects.filter(pk=onboarded_unit.pk).update(onboarding_status="failed")
    assert signing_service.sign_and_store(invoice).xml_signed == invoice.xml_signed


def test_unit_must_be_onboarded(egs_unit, make_invoice, simplified_payload):
    with pytest.raises(signing_service.SigningServiceError) as info:
        signing_service.sign_and_store(make_invoice(simplified_payload))
    assert info.value.code == "egs_unit_not_onboarded" and info.value.http_status == 409
    egs_unit.refresh_from_db()
    assert egs_unit.icv_counter == 0


def test_compliance_csid_only_is_not_onboarded(onboarded_unit, make_invoice, simplified_payload):
    onboarded_unit.onboarding_status = "compliance_checked"
    onboarded_unit.save()
    with pytest.raises(signing_service.SigningServiceError):
        signing_service.sign_and_store(make_invoice(simplified_payload))


@pytest.mark.parametrize("status", ["draft", "rejected", "error"])
def test_only_validated_invoices_can_be_signed(onboarded_unit, make_invoice, simplified_payload, status):
    invoice = make_invoice(simplified_payload)
    Invoice.objects.filter(pk=invoice.pk).update(status=status)
    with pytest.raises(signing_service.SigningServiceError) as info:
        signing_service.sign_and_store(invoice)
    assert info.value.code == "invoice_not_signable"


# --- Concurrency ---------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_concurrent_signing_gives_unique_consecutive_icvs(onboarded_unit, make_invoice, simplified_payload):
    invoices = [make_invoice(simplified_payload) for _ in range(8)]
    errors, barrier = [], threading.Barrier(len(invoices))

    def work(invoice):
        try:
            barrier.wait(timeout=10)
            signing_service.sign_and_store(invoice)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=work, args=(i,)) for i in invoices]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors

    signed = sorted(Invoice.objects.filter(status="signed"), key=lambda i: i.icv)
    assert [i.icv for i in signed] == list(range(1, 9))
    assert signed[0].pih == INITIAL_PIH
    for previous, current in zip(signed, signed[1:]):
        assert current.pih == previous.invoice_hash
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 8 and onboarded_unit.last_invoice_hash == signed[-1].invoice_hash


@pytest.mark.django_db(transaction=True)
def test_concurrent_signing_of_the_same_invoice_signs_once(onboarded_unit, make_invoice, simplified_payload):
    invoice = make_invoice(simplified_payload)
    results, barrier = [], threading.Barrier(4)

    def work():
        try:
            barrier.wait(timeout=10)
            results.append(signing_service.sign_and_store(invoice).xml_signed)
        finally:
            connection.close()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert len(results) == 4 and len(set(results)) == 1
    onboarded_unit.refresh_from_db()
    assert onboarded_unit.icv_counter == 1


# --- API ---------------------------------------------------------------------------------------


def _create(client, payload, **extra):
    return client.post("/api/v1/invoices/", {**payload, **extra}, format="json")


def test_api_sign_returns_chain_data(onboarded_unit, org_client, simplified_payload):
    uuid = _create(org_client, simplified_payload).json()["uuid"]
    response = org_client.post(f"/api/v1/invoices/{uuid}/sign/")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"uuid", "icv", "invoice_hash", "qr_code", "status"}
    assert body["uuid"] == uuid and body["icv"] == 1 and body["status"] == "signed"
    stored = Invoice.objects.get(uuid=uuid)
    assert body["invoice_hash"] == stored.invoice_hash and body["qr_code"] == stored.qr_code
    again = org_client.post(f"/api/v1/invoices/{uuid}/sign/")
    assert again.status_code == 200 and again.json() == body


def test_api_sign_requires_onboarded_unit(egs_unit, org_client, simplified_payload):
    uuid = _create(org_client, simplified_payload).json()["uuid"]
    response = org_client.post(f"/api/v1/invoices/{uuid}/sign/")
    assert response.status_code == 409
    assert response.json()["code"] == "egs_unit_not_onboarded"
    assert response.json()["message_ar"]


def test_api_sign_works_with_jwt_and_viewer_cannot_sign(onboarded_unit, org, org_client, make_user, simplified_payload):
    from tenants.models import Membership

    uuid = _create(org_client, simplified_payload).json()["uuid"]
    viewer = jwt_client(make_user(org, role=Membership.Role.VIEWER))
    assert viewer.post(f"/api/v1/invoices/{uuid}/sign/").status_code == 403
    admin = jwt_client(make_user(org, role=Membership.Role.ADMIN))
    assert admin.post(f"/api/v1/invoices/{uuid}/sign/").status_code == 200
    assert viewer.get(f"/api/v1/invoices/{uuid}/xml/").status_code == 200  # read-only access is fine


def test_api_xml_endpoint(onboarded_unit, org_client, simplified_payload):
    uuid = _create(org_client, simplified_payload, auto_submit=False).json()["uuid"]  # stored, not signed
    missing = org_client.get(f"/api/v1/invoices/{uuid}/xml/")
    assert missing.status_code == 404 and missing.json()["code"] == "invoice_not_signed"
    org_client.post(f"/api/v1/invoices/{uuid}/sign/")
    response = org_client.get(f"/api/v1/invoices/{uuid}/xml/")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/xml")
    assert response.content.decode() == Invoice.objects.get(uuid=uuid).xml_signed
    assert response.content.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')


def test_api_sign_and_xml_are_tenant_scoped(onboarded_unit, org_client, other_org_client, simplified_payload):
    uuid = _create(org_client, simplified_payload).json()["uuid"]
    org_client.post(f"/api/v1/invoices/{uuid}/sign/")
    assert other_org_client.post(f"/api/v1/invoices/{uuid}/sign/").status_code == 404
    assert other_org_client.get(f"/api/v1/invoices/{uuid}/xml/").status_code == 404


def test_api_auto_sign(onboarded_unit, org_client, simplified_payload):
    response = _create(org_client, simplified_payload, auto_sign=True)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "signed" and body["icv"] == 1 and body["qr_code"] and "signing_error" not in body


def test_api_default_is_sign_and_submit(onboarded_unit, org_client, simplified_payload):
    """Submission is the default: a plain POST signs the invoice and requests submission."""
    body = _create(org_client, simplified_payload).json()
    assert body["status"] == "signed" and body["icv"] == 1 and body["submit_requested_at"] and body["submit_disabled"] is False


def test_api_auto_submit_false_only_stores(onboarded_unit, org_client, simplified_payload):
    body = _create(org_client, simplified_payload, auto_submit=False).json()
    assert body["status"] == "validated" and body["icv"] is None and body["submit_disabled"] is True
    assert "signing_error" not in body


def test_api_auto_sign_failure_keeps_the_validated_invoice(egs_unit, org_client, simplified_payload):
    response = _create(org_client, simplified_payload, auto_sign=True)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "validated"
    assert body["signing_error"]["code"] == "egs_unit_not_onboarded"
    assert Invoice.objects.count() == 1


def test_api_auto_sign_replay_signs_a_previously_unsigned_invoice_once(onboarded_unit, org_client, simplified_payload):
    first = _create(org_client, simplified_payload, auto_submit=False).json()
    assert first["status"] == "validated"
    replay = _create(org_client, simplified_payload, auto_sign=True, auto_submit=False)
    assert replay.status_code == 200 and replay["Idempotent-Replayed"] == "true"
    assert replay.json()["status"] == "signed"
    third = _create(org_client, simplified_payload, auto_sign=True, auto_submit=False).json()
    assert third["invoice_hash"] == replay.json()["invoice_hash"] and third["icv"] == 1


def test_api_auto_sign_must_be_boolean(onboarded_unit, org_client, simplified_payload):
    assert _create(org_client, simplified_payload, auto_sign="maybe").status_code == 400
