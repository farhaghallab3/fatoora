from django.contrib import admin

from core.admin import HideEncryptedFieldsAdmin

from .models import EGSUnit, Invoice, InvoiceLine, OnboardingLog, Submission, WebhookDelivery, WebhookEndpoint


@admin.register(EGSUnit)
class EGSUnitAdmin(HideEncryptedFieldsAdmin):
    list_display = ["name", "organization", "invoice_types", "onboarding_status", "icv_counter", "is_active"]
    list_filter = ["onboarding_status", "invoice_types", "is_active"]
    search_fields = ["name", "serial_number", "organization__name"]
    readonly_fields = [
        "serial_number",
        "compliance_request_id",
        "onboarding_error",
        "onboarded_at",
        "icv_counter",
        "last_invoice_hash",
        "has_private_key",
        "has_compliance_csid",
        "has_production_csid",
        "credentials_need_attention",
        "queue_paused_at",
        "queue_pause_reason",
        "created_at",
        "updated_at",
    ]
    autocomplete_fields = ["organization"]

    @admin.display(boolean=True)
    def has_private_key(self, obj):
        return bool(obj.private_key)

    @admin.display(boolean=True)
    def has_compliance_csid(self, obj):
        return bool(obj.compliance_csid_token)

    @admin.display(boolean=True)
    def has_production_csid(self, obj):
        return bool(obj.production_csid_token)


class InvoiceLineInline(admin.TabularInline):
    model = InvoiceLine
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]


class SubmissionInline(admin.TabularInline):
    model = Submission
    extra = 0
    can_delete = False
    fields = ["attempt_number", "endpoint", "outcome", "response_status_code", "validation_status", "created_at"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["invoice_number", "organization", "invoice_type", "document_type", "status", "payable_amount", "issue_date"]
    list_filter = ["status", "invoice_type", "document_type"]
    search_fields = ["invoice_number", "external_id", "uuid", "organization__name", "buyer_name"]
    readonly_fields = [
        "uuid", "icv", "pih", "invoice_hash", "raw_payload", "created_at", "updated_at", "signed_at",
        "submit_requested_at", "enqueued_at", "lease_until", "attempt_count", "next_retry_at", "submission_endpoint",
        "submitted_at", "zatca_status", "zatca_warnings", "zatca_errors", "accepted_as_duplicate", "last_error",
        "cleared_xml", "cleared_qr_code", "deadline_alert_sent_at",
    ]
    date_hierarchy = "issue_date"
    inlines = [InvoiceLineInline, SubmissionInline]
    raw_id_fields = ["organization", "egs_unit"]


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ["invoice", "attempt_number", "endpoint", "outcome", "response_status_code", "validation_status", "created_at"]
    list_filter = ["endpoint", "validation_status", "outcome"]
    search_fields = ["invoice__invoice_number", "invoice__uuid"]
    raw_id_fields = ["invoice"]


@admin.register(OnboardingLog)
class OnboardingLogAdmin(admin.ModelAdmin):
    list_display = ["egs_unit", "step", "success", "response_status_code", "created_at"]
    list_filter = ["step", "success"]
    search_fields = ["egs_unit__name", "egs_unit__organization__name"]
    raw_id_fields = ["egs_unit"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(HideEncryptedFieldsAdmin):
    list_display = ["url", "organization", "is_active", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["url", "organization__name"]
    raw_id_fields = ["organization"]


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ["event", "endpoint", "status", "attempt_count", "response_status_code", "created_at"]
    list_filter = ["status", "event"]
    raw_id_fields = ["endpoint", "invoice"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False
