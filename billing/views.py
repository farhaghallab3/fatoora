from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from tenants.permissions import OrganizationPermission

from . import services
from .models import Plan


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = [
            "code", "name_ar", "name_en", "monthly_invoice_quota", "max_egs_units", "max_api_keys", "max_webhooks",
            "price_sar_monthly", "price_sar_yearly",
        ]
        read_only_fields = fields


class LimitSerializer(serializers.Serializer):
    used = serializers.IntegerField()
    max = serializers.IntegerField()


class BillingSerializer(serializers.Serializer):
    plan = PlanSerializer()
    status = serializers.CharField(help_text="trial / active / past_due / cancelled")
    paid_active = serializers.BooleanField(help_text="A paid plan whose period has not ended (needed for production).")
    current_period_start = serializers.DateTimeField(allow_null=True)
    period_end = serializers.DateTimeField(allow_null=True, help_text="End of the paid period (null on the free plan).")
    usage = serializers.DictField()
    limits = serializers.DictField(child=LimitSerializer())
    plans = PlanSerializer(many=True)
    sales_whatsapp_number = serializers.CharField(allow_blank=True)


class BillingView(APIView):
    """Plan, usage this month, limits and the plans to upgrade to. Dashboard users only (viewers may read)."""

    permission_classes = [IsAuthenticated, OrganizationPermission]
    allow_api_key = False

    @extend_schema(tags=["billing"], summary="Plan, usage and limits of the current organization", responses={200: BillingSerializer})
    def get(self, request):
        snapshot = services.usage_snapshot(request.organization)
        subscription = snapshot["subscription"]
        data = {
            "plan": snapshot["plan"],
            "status": subscription.status,
            "paid_active": snapshot["paid_active"],
            "current_period_start": subscription.current_period_start,
            "period_end": subscription.current_period_end,
            "usage": {
                "period": snapshot["period"],
                "signed": snapshot["signed"],
                "quota": snapshot["quota"],
                "remaining": snapshot["remaining"],
                "percent": snapshot["percent"],
                "resets_at": snapshot["resets_at"],
            },
            "limits": snapshot["limits"],
            "plans": Plan.objects.filter(is_active=True),
            "sales_whatsapp_number": settings.SALES_WHATSAPP_NUMBER,
        }
        return Response(BillingSerializer(data).data)
