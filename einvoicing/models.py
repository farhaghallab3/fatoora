import uuid

from django.conf import settings
from django.db import models

from core.fields import EncryptedTextField

from .constants import INITIAL_PIH

MONEY = {"max_digits": 15, "decimal_places": 2}


def generate_egs_serial_number() -> str:
    """ZATCA EGS serial number: 1-<solution name>|2-<model/version>|3-<unique id>."""
    return f"1-{settings.EGS_SOLUTION_NAME}|2-{settings.EGS_MODEL_NAME}|3-{uuid.uuid4()}"


class EGSUnit(models.Model):
    """An e-invoice generation solution/device registered with ZATCA for one organization."""

    class InvoiceTypes(models.TextChoices):
        STANDARD_ONLY = "standard_only", "Standard (B2B) only"
        SIMPLIFIED_ONLY = "simplified_only", "Simplified (B2C) only"
        BOTH = "both", "Standard and simplified"

    class OnboardingStatus(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        CSR_GENERATED = "csr_generated", "CSR generated"
        COMPLIANCE_CSID = "compliance_csid", "Compliance CSID issued"
        COMPLIANCE_CHECKED = "compliance_checked", "Compliance checks passed"
        PRODUCTION_CSID = "production_csid", "Production CSID issued"
        FAILED = "failed", "Failed"

    organization = models.ForeignKey("tenants.Organization", on_delete=models.CASCADE, related_name="egs_units")
    name = models.CharField(max_length=100, help_text="Branch / unit name. Used as the CSR OU (organizational unit).")
    common_name = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="CSR common name (CN): unique name of this EGS unit. Filled automatically when blank.",
    )
    vat_group_member_tin = models.CharField(
        "VAT group member TIN",
        max_length=10,
        blank=True,
        default="",
        help_text="Only for VAT groups (11th VAT digit is 1): the 10-digit TIN of the member using this unit.",
    )
    serial_number = models.CharField(max_length=255, unique=True, default=generate_egs_serial_number, editable=False)
    invoice_types = models.CharField(max_length=20, choices=InvoiceTypes.choices, default=InvoiceTypes.BOTH)
    onboarding_status = models.CharField(
        max_length=20, choices=OnboardingStatus.choices, default=OnboardingStatus.NOT_STARTED
    )

    # Secrets: encrypted at rest, never exposed by the API or admin.
    private_key = EncryptedTextField(blank=True, default="")
    csr = models.TextField(blank=True, default="")
    compliance_csid_token = EncryptedTextField(blank=True, default="")
    compliance_csid_secret = EncryptedTextField(blank=True, default="")
    production_csid_token = EncryptedTextField(blank=True, default="")
    production_csid_secret = EncryptedTextField(blank=True, default="")
    certificate = models.TextField(blank=True, default="")
    certificate_expires_at = models.DateTimeField(null=True, blank=True)
    compliance_request_id = models.CharField(max_length=64, blank=True, default="")
    onboarding_error = models.JSONField(null=True, blank=True, help_text="Last onboarding failure (bilingual).")
    onboarded_at = models.DateTimeField(
        null=True, blank=True, help_text="When the production CSID was issued (Phase 3). Null until then."
    )

    # Invoice chain state. Only change through einvoicing.services.reserve_icv / advance_chain.
    icv_counter = models.PositiveBigIntegerField(default=0)
    last_invoice_hash = models.CharField(max_length=128, default=INITIAL_PIH)

    # Submission queue health. A 401 from ZATCA sets these and pauses the unit's queue until the
    # credentials are replaced (new production CSID) or an admin resumes it.
    credentials_need_attention = models.BooleanField(default=False)
    queue_paused_at = models.DateTimeField(null=True, blank=True)
    queue_pause_reason = models.CharField(max_length=255, blank=True, default="")

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "EGS unit"

    def __str__(self):
        return f"{self.name} ({self.organization.name})"

    @property
    def queue_paused(self) -> bool:
        return self.queue_paused_at is not None

    def supports(self, invoice_type: str) -> bool:
        if self.invoice_types == self.InvoiceTypes.BOTH:
            return True
        return self.invoice_types == f"{invoice_type}_only"


class OnboardingLog(models.Model):
    """One onboarding step for an EGS unit (local CSR generation or a ZATCA call). Secrets redacted."""

    class Step(models.TextChoices):
        GENERATE_CSR = "generate_csr", "Generate CSR"
        COMPLIANCE_CSID = "compliance_csid", "Compliance CSID"
        COMPLIANCE_CHECK = "compliance_check", "Compliance check"
        PRODUCTION_CSID = "production_csid", "Production CSID"

    egs_unit = models.ForeignKey(EGSUnit, on_delete=models.CASCADE, related_name="onboarding_logs")
    step = models.CharField(max_length=20, choices=Step.choices)
    request_summary = models.JSONField(default=dict, blank=True)
    response_status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    success = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.egs_unit} {self.step} {'ok' if self.success else 'failed'}"


class Invoice(models.Model):
    class InvoiceType(models.TextChoices):
        STANDARD = "standard", "Standard (B2B)"
        SIMPLIFIED = "simplified", "Simplified (B2C)"

    class DocumentType(models.TextChoices):
        INVOICE = "invoice", "Invoice (388)"
        DEBIT_NOTE = "debit_note", "Debit note (383)"
        CREDIT_NOTE = "credit_note", "Credit note (381)"

    DOCUMENT_TYPE_CODES = {"invoice": "388", "debit_note": "383", "credit_note": "381"}

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        VALIDATED = "validated", "Validated"
        SIGNED = "signed", "Signed"
        SUBMITTING = "submitting", "Submitting (outcome at ZATCA unknown / in retry)"
        SUBMITTED = "submitted", "Submitted"
        CLEARED = "cleared", "Cleared"
        REPORTED = "reported", "Reported"
        REJECTED = "rejected", "Rejected"
        ERROR = "error", "Error"

    organization = models.ForeignKey("tenants.Organization", on_delete=models.CASCADE, related_name="invoices")
    egs_unit = models.ForeignKey(EGSUnit, on_delete=models.PROTECT, related_name="invoices")
    external_id = models.CharField(max_length=255, help_text="The client's own invoice ID (idempotency key).")
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    invoice_number = models.CharField(max_length=255)
    invoice_type = models.CharField(max_length=10, choices=InvoiceType.choices)
    document_type = models.CharField(max_length=12, choices=DocumentType.choices, default=DocumentType.INVOICE)
    issue_date = models.DateField()
    issue_time = models.TimeField()
    currency = models.CharField(max_length=3, default="SAR")

    # Buyer (optional for simplified invoices)
    buyer_name = models.CharField(max_length=255, blank=True, null=True)
    buyer_vat_number = models.CharField(max_length=15, blank=True, null=True)
    buyer_crn = models.CharField("buyer CRN", max_length=50, blank=True, null=True)
    buyer_street = models.CharField(max_length=255, blank=True, null=True)
    buyer_building_number = models.CharField(max_length=10, blank=True, null=True)
    buyer_city = models.CharField(max_length=100, blank=True, null=True)
    buyer_district = models.CharField(max_length=100, blank=True, null=True)
    buyer_additional_number = models.CharField(max_length=4, blank=True, null=True)
    buyer_province = models.CharField(max_length=100, blank=True, null=True)
    buyer_postal_code = models.CharField(max_length=10, blank=True, null=True)
    buyer_country_code = models.CharField(max_length=2, blank=True, null=True)

    billing_reference = models.CharField(max_length=255, blank=True, null=True)
    instruction_note = models.TextField(blank=True, null=True)

    # Totals (recalculated server-side)
    line_extension_amount = models.DecimalField(**MONEY)
    allowance_total = models.DecimalField(**MONEY, default=0)
    tax_exclusive_amount = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)
    tax_inclusive_amount = models.DecimalField(**MONEY)
    payable_amount = models.DecimalField(**MONEY)

    # Chain + ZATCA artifacts (filled in the signing phase)
    icv = models.PositiveBigIntegerField(null=True, blank=True)
    pih = models.CharField("previous invoice hash", max_length=128, blank=True, default="")
    invoice_hash = models.CharField(max_length=128, blank=True, default="")
    xml_unsigned = models.TextField(blank=True, default="")
    xml_signed = models.TextField(blank=True, default="")
    qr_code = models.TextField(blank=True, default="")

    # Submission to ZATCA (Phase 4). The signed XML above is NEVER rebuilt or re-signed on retry.
    signed_at = models.DateTimeField(null=True, blank=True)
    submit_requested_at = models.DateTimeField(
        null=True, blank=True, help_text="Set when the client asked for submission (auto_submit or /submit/)."
    )
    is_demo = models.BooleanField(
        default=False, help_text="Created with the dashboard's 'Send test invoice' (sandbox / simulation only)."
    )
    submit_disabled = models.BooleanField(
        default=False,
        help_text="The client opted out of automatic submission (auto_submit=false / sign with submit=false). "
        "Crash recovery leaves such invoices alone; an explicit /submit/ clears it.",
    )
    enqueued_at = models.DateTimeField(null=True, blank=True, help_text="When a submit task was last queued.")
    lease_until = models.DateTimeField(
        null=True, blank=True, help_text="A worker holds the invoice until then (prevents concurrent submission)."
    )
    attempt_count = models.PositiveSmallIntegerField(default=0, help_text="Attempts that reached the retry logic.")
    next_retry_at = models.DateTimeField(null=True, blank=True)
    submission_endpoint = models.CharField(max_length=10, blank=True, default="", help_text="clearance or reporting")
    submitted_at = models.DateTimeField(null=True, blank=True, help_text="When ZATCA accepted the invoice.")
    zatca_status = models.CharField(max_length=20, blank=True, default="", help_text="PASS / WARNING / ERROR")
    zatca_warnings = models.JSONField(default=list, blank=True)
    zatca_errors = models.JSONField(default=list, blank=True)
    accepted_as_duplicate = models.BooleanField(
        default=False, help_text="ZATCA answered that it already had this invoice; treated as success."
    )
    last_error = models.JSONField(null=True, blank=True, help_text="Last transport / HTTP failure (bilingual).")
    cleared_xml = models.TextField(blank=True, default="", help_text="ZATCA-stamped XML (clearance). Give this to the buyer.")
    cleared_qr_code = models.TextField(blank=True, default="", help_text="ZATCA's own QR from the cleared XML.")
    deadline_alert_sent_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "external_id"], name="unique_external_id_per_org"),
        ]
        indexes = [
            models.Index(fields=["organization", "invoice_number"]),
            models.Index(fields=["status", "submit_requested_at"], name="invoice_submit_queue_idx"),
        ]

    def __str__(self):
        return f"{self.invoice_number} ({self.get_invoice_type_display()}, {self.status})"

    @property
    def document_type_code(self) -> str:
        return self.DOCUMENT_TYPE_CODES[self.document_type]


class InvoiceLine(models.Model):
    class TaxCategory(models.TextChoices):
        STANDARD = "S", "S - Standard rate (15%)"
        ZERO = "Z", "Z - Zero rated (0%)"
        EXEMPT = "E", "E - Exempt"
        OUT_OF_SCOPE = "O", "O - Out of scope"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    line_number = models.PositiveIntegerField()
    name = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    unit_price = models.DecimalField(max_digits=18, decimal_places=6)
    discount = models.DecimalField(**MONEY, default=0)
    tax_category = models.CharField(max_length=1, choices=TaxCategory.choices)
    tax_percent = models.DecimalField(max_digits=5, decimal_places=2)
    exemption_reason_code = models.CharField(max_length=50, blank=True, null=True)
    exemption_reason_text = models.CharField(max_length=1000, blank=True, null=True)
    line_extension_amount = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)
    rounding_amount = models.DecimalField(**MONEY, help_text="Line amount including VAT.")

    class Meta:
        ordering = ["line_number"]
        constraints = [models.UniqueConstraint(fields=["invoice", "line_number"], name="unique_line_number")]

    def __str__(self):
        return f"{self.line_number}. {self.name}"


class Submission(models.Model):
    """One call to ZATCA (clearance / reporting / compliance) for an invoice."""

    class Endpoint(models.TextChoices):
        CLEARANCE = "clearance", "Clearance"
        REPORTING = "reporting", "Reporting"
        COMPLIANCE = "compliance", "Compliance"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="submissions")
    attempt_number = models.PositiveIntegerField()
    endpoint = models.CharField(max_length=20, choices=Endpoint.choices)
    request_body = models.JSONField(default=dict, blank=True)
    response_status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    validation_status = models.CharField(max_length=50, blank=True, default="")
    warnings = models.JSONField(default=list, blank=True)
    errors = models.JSONField(default=list, blank=True)
    outcome = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="in_flight, accepted, duplicate, rejected, unauthorized, retry, failed",
    )
    error_message = models.CharField(max_length=500, blank=True, default="")
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["invoice", "attempt_number"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "attempt_number"], name="unique_submission_attempt"),
        ]

    def __str__(self):
        return f"{self.invoice.invoice_number} #{self.attempt_number} ({self.endpoint})"


class WebhookEndpoint(models.Model):
    """A client URL that receives invoice events (HMAC-signed JSON)."""

    EVENT_CHOICES = [
        "invoice.signed",
        "invoice.cleared",
        "invoice.reported",
        "invoice.rejected",
        "invoice.error",
        "invoice.reporting_deadline_approaching",
        "usage.threshold",
    ]

    organization = models.ForeignKey("tenants.Organization", on_delete=models.CASCADE, related_name="webhook_endpoints")
    url = models.URLField(max_length=500)
    secret = EncryptedTextField(help_text="HMAC key. Shown once, at creation.")
    events = models.JSONField(default=list, blank=True, help_text="Event names to receive. Empty list = all events.")
    description = models.CharField(max_length=255, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.url} ({self.organization.name})"

    def wants(self, event: str) -> bool:
        return self.is_active and (not self.events or event in self.events)


class WebhookDelivery(models.Model):
    """One event to one endpoint, with its delivery attempts. Failures never touch the invoice."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Delivered"
        FAILED = "failed", "Failed (retries exhausted)"

    endpoint = models.ForeignKey(WebhookEndpoint, on_delete=models.CASCADE, related_name="deliveries")
    invoice = models.ForeignKey(Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name="webhook_deliveries")
    event = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    response_status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.TextField(blank=True, default="")
    error = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.event} -> {self.endpoint_id} ({self.status})"
