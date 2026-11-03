from django.contrib import admin, messages

from . import services
from .models import Plan, Subscription, UsageCounter


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["code", "name_en", "name_ar", "monthly_invoice_quota", "max_egs_units", "price_sar_monthly", "price_sar_yearly", "is_active"]
    list_editable = ["is_active"]


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ["organization", "plan", "status", "current_period_end", "updated_at"]
    list_filter = ["plan", "status"]
    search_fields = ["organization__name", "organization__vat_number"]
    raw_id_fields = ["organization"]
    actions = ["activate_one_month", "activate_one_year"]

    def _activate(self, request, queryset, months: int, label: str):
        for subscription in queryset.select_related("plan", "organization"):
            services.activate(subscription, months=months, note=f"Activated for {label} by {request.user}")
        self.message_user(request, f"Activated {queryset.count()} subscription(s) for {label}.", messages.SUCCESS)

    @admin.action(description="Activate for 1 month (extends a running period)")
    def activate_one_month(self, request, queryset):
        self._activate(request, queryset, 1, "1 month")

    @admin.action(description="Activate for 1 year (extends a running period)")
    def activate_one_year(self, request, queryset):
        self._activate(request, queryset, 12, "1 year")


@admin.register(UsageCounter)
class UsageCounterAdmin(admin.ModelAdmin):
    list_display = ["organization", "period", "signed_count", "notified_80", "notified_100"]
    list_filter = ["period"]
    search_fields = ["organization__name"]
    raw_id_fields = ["organization"]
