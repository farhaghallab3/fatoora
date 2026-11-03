from rest_framework.permissions import SAFE_METHODS, BasePermission

from api_keys.models import APIKey

from .services import ORGANIZATION_HEADER, resolve_membership


def is_api_key_request(request) -> bool:
    return isinstance(request.auth, APIKey)


class OrganizationPermission(BasePermission):
    """Resolves request.organization and enforces tenant-level access.

    - API key requests: the organization was set by APIKeyAuthentication. Views can opt out of
      API key access with `allow_api_key = False` (e.g. managing API keys themselves).
    - JWT requests: the user's membership decides the organization; viewers are read-only.
    """

    message = "You do not have permission to perform this action."
    code = "permission_denied"

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False

        if is_api_key_request(request):
            if not getattr(view, "allow_api_key", True):
                self.message, self.code = "This endpoint is only available to dashboard users.", "dashboard_only"
                return False
            return getattr(request, "organization", None) is not None

        membership = resolve_membership(request.user, request.META.get(ORGANIZATION_HEADER))
        if membership is None:
            self.message, self.code = "You are not a member of an active organization.", "no_organization"
            return False
        request.membership = membership
        request.organization = membership.organization

        if request.method in SAFE_METHODS or membership.can_write:
            return True
        self.message, self.code = "Your role does not allow this action.", "insufficient_role"
        return False


class OrganizationAdminPermission(BasePermission):
    """Owner/admin only, for every method (also GET). Use after OrganizationPermission,
    which resolves request.membership. API keys never pass."""

    message = "Your role does not allow this action."
    code = "insufficient_role"

    def has_permission(self, request, view):
        if is_api_key_request(request):
            self.message, self.code = "This endpoint is only available to dashboard users.", "dashboard_only"
            return False
        membership = getattr(request, "membership", None)
        return membership is not None and membership.can_write
