from rest_framework.permissions import IsAuthenticated

from .permissions import OrganizationPermission


class OrganizationScopedMixin:
    """Scope every queryset to request.organization and stamp it on created objects.

    Fails closed: with no resolved organization the queryset is empty.
    Set `organization_lookup` when the organization is reached through a relation.
    """

    permission_classes = [IsAuthenticated, OrganizationPermission]
    organization_lookup = "organization"
    allow_api_key = True

    def get_organization(self):
        return getattr(self.request, "organization", None)

    def get_queryset(self):
        queryset = super().get_queryset()
        organization = self.get_organization()
        if getattr(self, "swagger_fake_view", False) or organization is None:
            return queryset.none()
        return queryset.filter(**{self.organization_lookup: organization})

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["organization"] = self.get_organization()
        return context

    def perform_create(self, serializer):
        serializer.save(organization=self.get_organization())
