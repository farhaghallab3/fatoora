from django.conf import settings
from django.db import models

from core.validators import (
    additional_number_validator,
    building_number_validator,
    country_code_validator,
    crn_validator,
    postal_code_validator,
    vat_number_validator,
)


class Organization(models.Model):
    """A customer company (the tenant). All business data hangs off an organization."""

    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox (developer portal)"
        SIMULATION = "simulation", "Simulation"
        PRODUCTION = "production", "Production"

    name = models.CharField(max_length=255)
    name_ar = models.CharField("name (Arabic)", max_length=255, blank=True)
    vat_number = models.CharField(max_length=15, validators=[vat_number_validator])
    commercial_registration_number = models.CharField(
        "commercial registration number (CRN)", max_length=10, validators=[crn_validator]
    )

    street = models.CharField(max_length=255)
    building_number = models.CharField(max_length=4, validators=[building_number_validator])
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    province = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Region / province of the national address, sent as CountrySubentity (e.g. Riyadh Region).",
    )
    additional_number = models.CharField(
        max_length=4,
        blank=True,
        default="",
        validators=[additional_number_validator],
        help_text="National address additional number (4 digits), sent as PlotIdentification. ZATCA's SDK rules "
        "(BR-KSA-09) require it in the seller address; the live sandbox does not. Set it.",
    )
    postal_code = models.CharField(max_length=5, validators=[postal_code_validator])
    country_code = models.CharField(max_length=2, default="SA", validators=[country_code_validator])
    short_address = models.CharField(
        max_length=8,
        blank=True,
        default="",
        help_text="National address short code (e.g. RRRD2929). Used in the ZATCA CSR; city is used when blank.",
    )
    industry = models.CharField(
        max_length=64, default="Other", help_text="Business category sent to ZATCA in the CSR (e.g. Retail)."
    )

    environment = models.CharField(max_length=20, choices=Environment.choices, default=Environment.SANDBOX)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="Membership", related_name="organizations", blank=True
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.vat_number})"


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Admin"
        VIEWER = "viewer", "Viewer"

    WRITE_ROLES = (Role.OWNER, Role.ADMIN)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.VIEWER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "organization"], name="unique_membership")]
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.user} @ {self.organization.name} ({self.role})"

    @property
    def can_write(self) -> bool:
        return self.role in self.WRITE_ROLES
