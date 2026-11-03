import base64
import json

import httpx
import pytest
import respx

from einvoicing.zatca.client import ZatcaClient, extract_error
from einvoicing.zatca.environments import get_environment
from einvoicing.zatca.exceptions import ZatcaAPIError, ZatcaInvalidResponseError, ZatcaUnavailableError

from .zatca_helpers import FAKE_SECRET, SANDBOX_URL

CSR_PEM = "-----BEGIN CERTIFICATE REQUEST-----\nMIIB\n-----END CERTIFICATE REQUEST-----\n"
OK_BODY = {"requestID": 42, "dispositionMessage": "ISSUED", "binarySecurityToken": "VE9LRU4=", "secret": FAKE_SECRET}


@pytest.fixture
def client():
    return ZatcaClient(environment=get_environment("sandbox"))


@pytest.mark.parametrize(
    "env, url",
    [
        ("sandbox", "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal/compliance"),
        ("simulation", "https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation/compliance"),
        ("production", "https://gw-fatoora.zatca.gov.sa/e-invoicing/core/compliance"),
    ],
)
def test_environment_urls(env, url):
    assert get_environment(env).url("compliance") == url


def test_base_url_override(settings):
    settings.ZATCA_BASE_URLS = {**settings.ZATCA_BASE_URLS, "sandbox": "http://mock.local/zatca/"}
    assert get_environment("sandbox").url("/compliance") == "http://mock.local/zatca/compliance"


@respx.mock
def test_compliance_csid_request_shape(client):
    route = respx.post(f"{SANDBOX_URL}/compliance").mock(return_value=httpx.Response(200, json=OK_BODY))
    result = client.request_compliance_csid(CSR_PEM, "123345")

    request = route.calls.last.request
    assert request.headers["Accept-Version"] == "V2"
    assert request.headers["Accept-Language"] == "en"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["OTP"] == "123345"
    assert "Authorization" not in request.headers
    assert json.loads(request.content) == {"csr": base64.b64encode(CSR_PEM.encode()).decode()}

    assert result.request_id == "42"
    assert result.binary_security_token == "VE9LRU4="
    assert result.secret == FAKE_SECRET
    assert FAKE_SECRET not in repr(result)
    # stored call record is redacted
    assert result.call.request_summary["headers"]["OTP"] == "[REDACTED]"
    assert result.call.response_body["secret"] == "[REDACTED]"
    assert result.call.response_body["binarySecurityToken"] == "[REDACTED]"
    assert result.call.response_body["requestID"] == 42


@respx.mock
def test_4xx_is_not_retried_and_maps_error(client):
    route = respx.post(f"{SANDBOX_URL}/compliance").mock(
        return_value=httpx.Response(
            400,
            json={"errorCode": "400", "errorCategory": "Invalid-CSR", "errorMessage": "The provided CSR is invalid."},
        )
    )
    with pytest.raises(ZatcaAPIError) as info:
        client.request_compliance_csid(CSR_PEM, "123345")
    assert route.call_count == 1
    assert info.value.status_code == 400
    assert info.value.code == "zatca_invalid_csr"
    assert info.value.zatca_message == "The provided CSR is invalid."
    assert info.value.call.attempts == 1


@respx.mock
def test_5xx_is_retried_then_succeeds(client):
    route = respx.post(f"{SANDBOX_URL}/compliance").mock(
        side_effect=[httpx.Response(503, text="busy"), httpx.Response(500), httpx.Response(200, json=OK_BODY)]
    )
    result = client.request_compliance_csid(CSR_PEM, "123345")
    assert route.call_count == 3
    assert result.call.attempts == 3


@respx.mock
def test_5xx_gives_up_after_max_retries(client, settings):
    route = respx.post(f"{SANDBOX_URL}/compliance").mock(return_value=httpx.Response(502))
    with pytest.raises(ZatcaUnavailableError) as info:
        client.request_compliance_csid(CSR_PEM, "123345")
    assert route.call_count == 1 + settings.ZATCA_MAX_RETRIES
    assert info.value.status_code == 502


@respx.mock
def test_network_errors_are_retried(client):
    route = respx.post(f"{SANDBOX_URL}/compliance").mock(
        side_effect=[httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), httpx.Response(200, json=OK_BODY)]
    )
    assert client.request_compliance_csid(CSR_PEM, "123345").request_id == "42"
    assert route.call_count == 3


@respx.mock
def test_network_errors_give_up(client):
    respx.post(f"{SANDBOX_URL}/compliance").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(ZatcaUnavailableError):
        client.request_compliance_csid(CSR_PEM, "123345")


@respx.mock
def test_backoff_doubles(settings):
    settings.ZATCA_RETRY_BACKOFF = 1.0
    sleeps = []
    client = ZatcaClient(environment=get_environment("sandbox"), sleep=sleeps.append)
    respx.post(f"{SANDBOX_URL}/compliance").mock(return_value=httpx.Response(500))
    with pytest.raises(ZatcaUnavailableError):
        client.request_compliance_csid(CSR_PEM, "123345")
    assert sleeps == [1.0, 2.0]


@respx.mock
def test_success_without_token_is_invalid_response(client):
    respx.post(f"{SANDBOX_URL}/compliance").mock(return_value=httpx.Response(200, json={"requestID": 1}))
    with pytest.raises(ZatcaInvalidResponseError):
        client.request_compliance_csid(CSR_PEM, "123345")


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"errorCode": "400", "errorCategory": "Invalid-OTP", "errorMessage": "OTP is invalid"}, ("Invalid-OTP", "OTP is invalid")),
        ({"code": "Invalid-Request", "message": "Bad"}, ("Invalid-Request", "Bad")),
        ({"errors": ["first", {"code": "X", "message": "second"}]}, ("X", "first; second")),
        ({"validationResults": {"errorMessages": [{"code": "BR-KSA-01", "message": "m"}]}}, ("BR-KSA-01", "m")),
        ("<html>Bad gateway</html>", ("", "<html>Bad gateway</html>")),
        (None, ("", "")),
    ],
)
def test_extract_error(body, expected):
    assert extract_error(body) == expected


def test_basic_auth_header():
    assert ZatcaClient.basic_auth("tok", "sec") == "Basic " + base64.b64encode(b"tok:sec").decode()
