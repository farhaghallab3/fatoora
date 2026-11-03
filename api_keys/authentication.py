from rest_framework import authentication, exceptions

from . import services


class APIKeyClient:
    """The request.user for API key requests: an external system acting for one organization."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    is_staff = False
    is_superuser = False
    pk = None
    id = None

    def __init__(self, api_key):
        self.api_key = api_key
        self.organization = api_key.organization

    def __str__(self):
        return f"api-key:{self.api_key.display_prefix}"


class APIKeyAuthentication(authentication.BaseAuthentication):
    """Authorization: Api-Key fc_live_xxx  ->  request.user = APIKeyClient, request.auth = APIKey."""

    keyword = "Api-Key"

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).split()
        if not header or header[0].lower() != self.keyword.lower().encode():
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed(
                "Invalid Authorization header. Use: Api-Key <key>.", code="malformed_api_key_header"
            )
        try:
            raw_key = header[1].decode("utf-8")
        except UnicodeError as exc:
            raise exceptions.AuthenticationFailed("Invalid API key.", code="invalid_api_key") from exc

        api_key = services.authenticate_key(raw_key)
        if api_key is None:
            raise exceptions.AuthenticationFailed("Invalid or revoked API key.", code="invalid_api_key")

        request.organization = api_key.organization
        return APIKeyClient(api_key), api_key

    def authenticate_header(self, request):
        return self.keyword
