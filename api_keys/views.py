from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from billing import services as billing
from tenants.mixins import OrganizationScopedMixin

from . import services
from .models import APIKey
from .serializers import APIKeyCreatedSerializer, APIKeySerializer


@extend_schema_view(
    list=extend_schema(tags=["api-keys"]),
    retrieve=extend_schema(tags=["api-keys"]),
    create=extend_schema(tags=["api-keys"], responses={201: APIKeyCreatedSerializer}),
    destroy=extend_schema(tags=["api-keys"], summary="Revoke an API key"),
)
class APIKeyViewSet(
    OrganizationScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Manage API keys (dashboard users only). The full key is returned only once, on creation."""

    queryset = APIKey.objects.all()
    serializer_class = APIKeySerializer
    allow_api_key = False

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with billing.guard_resource(self.get_organization(), "api_keys"):  # plan limit, 402 when reached
            api_key, raw_key = services.create_api_key(
                organization=self.get_organization(),
                name=serializer.validated_data["name"],
                mode=serializer.validated_data.get("mode"),
            )
        api_key.key = raw_key
        return Response(APIKeyCreatedSerializer(api_key).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        services.revoke_api_key(instance)
