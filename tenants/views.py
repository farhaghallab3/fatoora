from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics

from .mixins import OrganizationScopedMixin
from .models import Organization
from .serializers import OrganizationSerializer


@extend_schema_view(
    get=extend_schema(tags=["organization"], summary="Get the current organization"),
    patch=extend_schema(tags=["organization"], summary="Update the current organization (owner/admin)"),
)
class CurrentOrganizationView(OrganizationScopedMixin, generics.RetrieveUpdateAPIView):
    """The organization the caller is acting for (JWT users: X-Organization-ID header to choose)."""

    serializer_class = OrganizationSerializer
    queryset = Organization.objects.all()
    organization_lookup = "pk"
    allow_api_key = False
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        organization = self.get_organization()
        if getattr(self, "swagger_fake_view", False) or organization is None:
            return Organization.objects.none()
        return Organization.objects.filter(pk=organization.pk)

    def get_object(self):
        obj = generics.get_object_or_404(self.get_queryset())
        self.check_object_permissions(self.request, obj)
        return obj
