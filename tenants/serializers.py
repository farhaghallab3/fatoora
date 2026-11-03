from rest_framework import serializers

from core.errors import bilingual

from .models import Membership, Organization


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "name_ar",
            "vat_number",
            "commercial_registration_number",
            "street",
            "building_number",
            "city",
            "district",
            "additional_number",
            "province",
            "postal_code",
            "country_code",
            "short_address",
            "industry",
            "environment",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def validate_vat_number(self, value):
        """The VAT number is bound to the ZATCA certificate, so it can only be corrected while testing (sandbox):
        e.g. switching to ZATCA's shared test VAT number. Never once the organization is in simulation or production."""
        if self.instance is not None and value != self.instance.vat_number:
            if self.instance.environment != Organization.Environment.SANDBOX:
                raise serializers.ValidationError(bilingual("vat_locked"))
        return value

    def validate_environment(self, value):
        """Production needs an active paid plan: also when registering, so signing up cannot skip the plan."""
        from billing import services as billing

        if value == Organization.Environment.PRODUCTION and (self.instance is None or self.instance.environment != value):
            if self.instance is None or not billing.can_use_production(self.instance):
                raise serializers.ValidationError(bilingual("production_requires_plan"))
        return value


class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ["role", "created_at"]
        read_only_fields = fields
