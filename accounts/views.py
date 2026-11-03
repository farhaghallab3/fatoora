from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.throttling import RegisterRateThrottle
from tenants.models import Membership
from tenants.permissions import is_api_key_request
from tenants.services import ORGANIZATION_HEADER, resolve_membership

from . import services
from .serializers import MeSerializer, RegisterResponseSerializer, RegisterSerializer


class RegisterView(APIView):
    """Create a user, their organization and an owner membership. Returns JWT tokens."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [RegisterRateThrottle]

    @extend_schema(request=RegisterSerializer, responses={201: RegisterResponseSerializer}, tags=["auth"])
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        user, organization = services.register_owner(
            email=data.pop("email"),
            password=data.pop("password"),
            organization_data=data.pop("organization"),
            **data,
        )
        return Response(RegisterResponseSerializer.build(user, organization), status=status.HTTP_201_CREATED)


class MeView(APIView):
    """Who is calling: the user, every active organization they belong to (with their role) and the one in use."""

    @extend_schema(responses={200: MeSerializer}, tags=["auth"], summary="Current user, organizations and roles (JWT only)")
    def get(self, request):
        if is_api_key_request(request):
            return Response({"code": "dashboard_only", "message_en": "Dashboard users only.", "message_ar": "هذه الخدمة للوحة التحكم فقط."}, status=403)
        memberships = list(Membership.objects.select_related("organization").filter(user=request.user, organization__is_active=True).order_by("created_at"))
        current = resolve_membership(request.user, request.META.get(ORGANIZATION_HEADER))
        return Response(MeSerializer.build(request.user, memberships, current))
