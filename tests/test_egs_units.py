import pytest
from django.db import connection, transaction

from einvoicing import services
from einvoicing.constants import INITIAL_PIH
from einvoicing.models import EGSUnit

from .conftest import jwt_client

pytestmark = pytest.mark.django_db


def test_initial_pih_is_zatca_value():
    assert INITIAL_PIH == "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="


def test_create_egs_unit_generates_serial_and_defaults(org, make_user):
    client = jwt_client(make_user(org))
    response = client.post("/api/v1/egs-units/", {"name": "Branch 1 POS", "invoice_types": "both"}, format="json")
    assert response.status_code == 201
    body = response.json()
    assert body["serial_number"].startswith("1-FatooraConnect|2-1.0|3-")
    assert body["onboarding_status"] == "not_started"
    assert body["icv_counter"] == 0
    assert body["last_invoice_hash"] == INITIAL_PIH
    assert body["has_private_key"] is False
    assert "private_key" not in body
    assert EGSUnit.objects.get().organization == org


def test_read_only_fields_cannot_be_written(org, make_user, egs_unit):
    client = jwt_client(make_user(org))
    client.patch(f"/api/v1/egs-units/{egs_unit.pk}/", {"icv_counter": 99, "onboarding_status": "production_csid"}, format="json")
    egs_unit.refresh_from_db()
    assert egs_unit.icv_counter == 0
    assert egs_unit.onboarding_status == "not_started"


def test_cannot_delete_egs_unit_with_invoices(org, make_user, egs_unit, org_client, simplified_payload):
    org_client.post("/api/v1/invoices/", simplified_payload, format="json")
    client = jwt_client(make_user(org))
    response = client.delete(f"/api/v1/egs-units/{egs_unit.pk}/")
    assert response.status_code == 409
    assert response.json()["code"] == "egs_unit_in_use"


def test_secrets_are_encrypted_at_rest(egs_unit):
    egs_unit.private_key = "-----BEGIN EC PRIVATE KEY-----secret"
    egs_unit.production_csid_secret = "csid-secret"
    egs_unit.save()

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT private_key, production_csid_secret FROM einvoicing_egsunit WHERE id = %s", [egs_unit.pk]
        )
        raw_private_key, raw_secret = cursor.fetchone()
    assert "secret" not in raw_private_key and raw_private_key.startswith("gAAAA")
    assert raw_secret != "csid-secret"

    reloaded = EGSUnit.objects.get(pk=egs_unit.pk)
    assert reloaded.private_key == "-----BEGIN EC PRIVATE KEY-----secret"
    assert reloaded.production_csid_secret == "csid-secret"


def test_reserve_icv_increments_and_returns_pih(egs_unit):
    with transaction.atomic():
        assert services.reserve_icv(egs_unit.pk) == (1, INITIAL_PIH)
        services.advance_chain(egs_unit.pk, "hash-1")
    with transaction.atomic():
        assert services.reserve_icv(egs_unit.pk) == (2, "hash-1")
    egs_unit.refresh_from_db()
    assert egs_unit.icv_counter == 2


@pytest.mark.django_db(transaction=True)
def test_reserve_icv_requires_transaction(egs_unit):
    with pytest.raises(RuntimeError):
        services.reserve_icv(egs_unit.pk)


@pytest.mark.django_db(transaction=True)
def test_reserve_icv_is_safe_under_concurrency(org):
    import threading

    unit = EGSUnit.objects.create(organization=org, name="Busy POS")
    icvs = []
    lock = threading.Lock()

    def worker():
        try:
            for _ in range(5):
                with transaction.atomic():
                    icv, _ = services.reserve_icv(unit.pk)
                with lock:
                    icvs.append(icv)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(icvs) == list(range(1, 21))
