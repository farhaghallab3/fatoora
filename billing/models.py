from django.db import models


class Plan(models.Model):
    """A subscription plan. Activated by hand (no payment gateway): see the Subscription admin actions."""

    code = models.SlugField(max_length=32, unique=True)
    name_ar = models.CharField(max_length=100)
    name_en = models.CharField(max_length=100)
    monthly_invoice_quota = models.PositiveIntegerField(help_text="Invoices that may be SIGNED per calendar month (Asia/Riyadh).")
    max_egs_units = models.PositiveSmallIntegerField()
    max_api_keys = models.PositiveSmallIntegerField(help_text="Active (not revoked) keys.")
    max_webhooks = models.PositiveSmallIntegerField()
    price_sar_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    price_sar_yearly = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True, help_text="Inactive plans are hidden from the comparison table.")
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price_sar_monthly"]

    def __str__(self):
        return self.name_en

    @property
    def is_paid(self) -> bool:
        return self.price_sar_monthly > 0


class Subscription(models.Model):
    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.OneToOneField("tenants.Organization", on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="", help_text="Internal notes: payment reference, who activated it, ...")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.organization} - {self.plan} ({self.status})"


class UsageCounter(models.Model):
    """Invoices SIGNED by an organization in one calendar month. One row per (organization, month), updated inside
    the signing transaction under a row lock, so the count can neither be skipped nor exceed the quota."""

    organization = models.ForeignKey("tenants.Organization", on_delete=models.CASCADE, related_name="usage_counters")
    period = models.CharField(max_length=7, help_text="YYYY-MM in Asia/Riyadh.")
    signed_count = models.PositiveIntegerField(default=0)
    notified_80 = models.BooleanField(default=False)
    notified_100 = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "period"], name="unique_usage_per_org_period")]
        ordering = ["-period"]

    def __str__(self):
        return f"{self.organization} {self.period}: {self.signed_count}"
