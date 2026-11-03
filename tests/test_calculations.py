from decimal import Decimal

import pytest

from einvoicing.calculations import calculate_line, calculate_totals, within_tolerance
from einvoicing.models import Invoice

D = Decimal


def test_calculate_line_rounds_half_up():
    amounts = calculate_line(D("3"), D("3.335"), D("0"), D("15"))
    assert amounts.line_extension_amount == D("10.01")  # 10.005 -> 10.01
    assert amounts.tax_amount == D("1.50")  # 1.5015 -> 1.50
    assert amounts.rounding_amount == D("11.51")


def test_calculate_totals_mixed_categories():
    lines = [
        {"quantity": D("2"), "unit_price": D("50"), "discount": D("0"), "tax_category": "S", "tax_percent": D("15")},
        {"quantity": D("1"), "unit_price": D("30"), "discount": D("0"), "tax_category": "Z", "tax_percent": D("0")},
    ]
    totals = calculate_totals(lines)
    assert totals.line_extension_amount == D("130.00")
    assert totals.tax_exclusive_amount == D("130.00")
    assert totals.tax_amount == D("15.00")
    assert totals.tax_inclusive_amount == D("145.00")
    assert totals.payable_amount == D("145.00")
    assert [(s.tax_category, s.taxable_amount) for s in totals.tax_subtotals] == [("S", D("100")), ("Z", D("30"))]


def test_calculate_totals_with_document_allowance():
    lines = [{"quantity": D("1"), "unit_price": D("200"), "discount": D("0"), "tax_category": "S", "tax_percent": D("15")}]
    totals = calculate_totals(lines, allowance_total=D("20"))
    assert totals.tax_exclusive_amount == D("180.00")
    assert totals.tax_amount == D("27.00")
    assert totals.payable_amount == D("207.00")


def test_tolerance():
    assert within_tolerance(D("10.00"), D("10.01"))
    assert within_tolerance(D("10.00"), D("9.99"))
    assert not within_tolerance(D("10.00"), D("10.02"))


@pytest.mark.django_db
def test_server_recalculates_and_stores_totals(org_client, simplified_payload):
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["status"] == "validated"
    assert body["payable_amount"] == "46.00"
    assert [line["line_extension_amount"] for line in body["lines"]] == ["20.00", "20.00"]
    assert [line["rounding_amount"] for line in body["lines"]] == ["23.00", "23.00"]


@pytest.mark.django_db
def test_totals_within_tolerance_are_accepted(org_client, simplified_payload):
    simplified_payload["tax_amount"] = "6.01"
    simplified_payload["tax_inclusive_amount"] = "46.01"
    simplified_payload["payable_amount"] = "45.99"
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 201
    # Stored totals are the server's, not the client's.
    assert Invoice.objects.get().tax_amount == D("6.00")


@pytest.mark.django_db
def test_totals_mismatch_is_rejected_with_clear_error(org_client, simplified_payload):
    simplified_payload["tax_amount"] = "7.00"
    simplified_payload["payable_amount"] = "50.00"
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "validation_error"
    tax_error = body["errors"]["tax_amount"][0]
    assert tax_error["code"] == "total_mismatch"
    assert "expected 6.00" in tax_error["message_en"]
    assert "6.00" in tax_error["message_ar"]
    assert body["errors"]["payable_amount"][0]["code"] == "total_mismatch"
    assert not Invoice.objects.exists()


@pytest.mark.django_db
def test_line_amount_mismatch_is_rejected(org_client, simplified_payload):
    simplified_payload["lines"][0]["line_extension_amount"] = "25.00"
    response = org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    assert response.status_code == 400
    assert response.json()["errors"]["lines"]["0"]["line_extension_amount"][0]["code"] == "line_total_mismatch"
