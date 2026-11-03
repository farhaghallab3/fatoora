from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from core.errors import bilingual
from tenants.serializers import OrganizationSerializer

from .models import User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "first_name", "last_name", "date_joined"]
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    organization = OrganizationSerializer()

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError([bilingual("email_taken")])
        return value

    def validate(self, attrs):
        candidate = User(email=attrs["email"], first_name=attrs.get("first_name", ""), last_name=attrs.get("last_name", ""))
        try:
            password_validation.validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                {"password": [bilingual("weak_password", detail=" ".join(exc.messages))]}
            ) from exc
        return attrs


class RegisterResponseSerializer(serializers.Serializer):
    user = UserSerializer()
    organization = OrganizationSerializer()
    access = serializers.CharField()
    refresh = serializers.CharField()

    @staticmethod
    def build(user, organization) -> dict:
        refresh = RefreshToken.for_user(user)
        return {
            "user": UserSerializer(user).data,
            "organization": OrganizationSerializer(organization).data,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


class MembershipOrganizationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    name_ar = serializers.CharField(allow_blank=True)
    vat_number = serializers.CharField()
    environment = serializers.CharField()
    role = serializers.CharField()
    can_write = serializers.BooleanField()


class MeSerializer(serializers.Serializer):
    user = UserSerializer()
    organizations = MembershipOrganizationSerializer(many=True)
    current_organization_id = serializers.IntegerField(allow_null=True)

    @staticmethod
    def build(user, memberships, current) -> dict:
        return {
            "user": UserSerializer(user).data,
            "organizations": [
                {
                    "id": m.organization_id,
                    "name": m.organization.name,
                    "name_ar": m.organization.name_ar,
                    "vat_number": m.organization.vat_number,
                    "environment": m.organization.environment,
                    "role": m.role,
                    "can_write": m.can_write,
                }
                for m in memberships
            ],
            "current_organization_id": current.organization_id if current else None,
        }
