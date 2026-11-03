import threading

import pytest
from django.db import connection

from einvoicing.models import EGSUnit, Invoice

pytestmark = pytest.mark.django_db


# --- Idempotency -------------------------------------------------------------------------------


def test_same_external_id_returns_existing_invoice(org_client, simplified_payload):
    first = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert first.status_code == 201

    second = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert second.status_code == 200
    assert second["Idempotent-Replayed"] == "true"
    assert second.json()["uuid"] == first.json()["uuid"]
    assert Invoice.objects.count() == 1


def test_resend_with_changed_payload_still_returns_original(org_client, simplified_payload):
    first = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    simplified_payload["invoice_number"] = "CHANGED"
    second = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert second.status_code == 200
    assert second.json()["invoice_number"] == first.json()["invoice_number"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicates_create_one_invoice(org, egs_unit, simplified_payload):
    from .conftest import api_key_client

    results = []

    def submit():
        try:
            client = api_key_client(org)
            results.append(client.post("/api/v1/invoices/", simplified_payload, format="json").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=submit) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert Invoice.objects.filter(organization=org).count() == 1
    assert sorted(results).count(201) == 1
    assert all(code in (200, 201) for code in results)


# --- Business rules ----------------------------------------------------------------------------


def test_raw_payload_is_stored(org_client, simplified_payload):
    org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert Invoice.objects.get().raw_payload["external_id"] == "POS-0001"


def test_standard_invoice_requires_buyer(org_client, standard_payload):
    del standard_payload["buyer"]
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["buyer"][0]["code"] == "buyer_required"


@pytest.mark.parametrize("field", ["name", "vat_number", "street", "postal_code"])
def test_standard_invoice_requires_buyer_fields(org_client, standard_payload, field):
    standard_payload["buyer"][field] = ""
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["buyer"][field][0]["code"] == "buyer_field_required"


def test_standard_invoice_with_buyer_is_created(org_client, standard_payload):
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.status_code == 201, response.json()
    assert response.json()["buyer"]["vat_number"] == standard_payload["buyer"]["vat_number"]


def test_saudi_buyer_vat_is_validated(org_client, standard_payload):
    standard_payload["buyer"]["vat_number"] = "123456789012345"
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["buyer"]["vat_number"][0]["code"] == "invalid_vat_number"


@pytest.mark.parametrize("document_type", ["credit_note", "debit_note"])
def test_notes_require_billing_reference_and_reason(org_client, simplified_payload, document_type):
    simplified_payload["document_type"] = document_type
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 400
    errors = response.json()["errors"]
    assert errors["billing_reference"][0]["code"] == "billing_reference_required"
    assert errors["instruction_note"][0]["code"] == "instruction_note_required"

    simplified_payload.update({"billing_reference": "INV-0000", "instruction_note": "Returned goods"})
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201


@pytest.mark.parametrize("category", ["Z", "E", "O"])
def test_exempt_categories_require_reason(org_client, simplified_payload, category):
    simplified_payload["lines"] = [{"name": "Item", "quantity": "1", "unit_price": "100", "tax_category": category}]
    simplified_payload.update(
        line_extension_amount="100.00",
        tax_exclusive_amount="100.00",
        tax_amount="0.00",
        tax_inclusive_amount="100.00",
        payable_amount="100.00",
    )
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 400
    error = response.json()["errors"]["lines"]["0"]["exemption_reason_code"][0]
    assert error["code"] == "exemption_reason_required"
    assert error["message_ar"]

    code = {"Z": "VATEX-SA-32", "E": "VATEX-SA-29", "O": "VATEX-SA-OOS"}[category]
    simplified_payload["lines"][0].update(exemption_reason_code=code, exemption_reason_text="Reason")
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201, response.json()


def test_exemption_code_must_match_category(org_client, simplified_payload):
    simplified_payload["lines"] = [
        {
            "name": "Item",
            "quantity": "1",
            "unit_price": "100",
            "tax_category": "Z",
            "exemption_reason_code": "VATEX-SA-OOS",
            "exemption_reason_text": "Wrong",
        }
    ]
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.json()["errors"]["lines"]["0"]["exemption_reason_code"][0]["code"] == "invalid_exemption_reason_code"


def test_standard_category_must_be_15_percent(org_client, simplified_payload):
    simplified_payload["lines"][0]["tax_percent"] = "5"
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.json()["errors"]["lines"]["0"]["tax_percent"][0]["code"] == "invalid_tax_percent"


def test_missing_fields_get_bilingual_errors(org_client):
    response = org_client.post("/api/v1/invoices/", {}, format="json")
    assert response.status_code == 400
    error = response.json()["errors"]["external_id"][0]
    assert error == {"code": "required", "message_en": "This field is required.", "message_ar": "هذا الحقل مطلوب."}


# --- EGS unit selection ------------------------------------------------------------------------


def test_egs_unit_must_support_invoice_type(org_client, egs_unit, standard_payload):
    egs_unit.invoice_types = EGSUnit.InvoiceTypes.SIMPLIFIED_ONLY
    egs_unit.save()
    response = org_client.post("/api/v1/invoices/", standard_payload, format="json")
    assert response.json()["errors"]["egs_unit_id"][0]["code"] == "egs_unit_invoice_type"


def test_several_egs_units_require_explicit_choice(org, org_client, egs_unit, simplified_payload):
    second = EGSUnit.objects.create(organization=org, name="Second POS")
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.json()["errors"]["egs_unit_id"][0]["code"] == "egs_unit_required"

    simplified_payload["egs_unit_id"] = second.pk
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201
    assert response.json()["egs_unit_id"] == second.pk


def test_list_filters_and_detail(org_client, simplified_payload, standard_payload):
    org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    created = org_client.post("/api/v1/invoices/", standard_payload, format="json").json()
    body = org_client.get("/api/v1/invoices/?invoice_type=standard").json()
    assert body["count"] == 1
    assert "lines" not in body["results"][0]
    detail = org_client.get(f"/api/v1/invoices/{created['uuid']}/").json()
    assert len(detail["lines"]) == 2
