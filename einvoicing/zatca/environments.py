"""ZATCA endpoints and certificate template names per Organization.environment.

Base URLs can be overridden with ZATCA_SANDBOX_URL / ZATCA_SIMULATION_URL / ZATCA_PRODUCTION_URL
(see config/settings/base.py), e.g. to point tests or a proxy elsewhere.
"""
from dataclasses import dataclass

from django.conf import settings

SANDBOX = "sandbox"
SIMULATION = "simulation"
PRODUCTION = "production"

# Value of the certificate template name extension (OID 1.3.6.1.4.1.311.20.2) in the CSR.
CERTIFICATE_TEMPLATE_NAMES = {
    SANDBOX: "TSTZATCA-Code-Signing",
    SIMULATION: "PREZATCA-Code-Signing",
    PRODUCTION: "ZATCA-Code-Signing",
}


@dataclass(frozen=True)
class ZatcaEnvironment:
    name: str
    base_url: str
    template_name: str

    def url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"


def get_environment(name: str) -> ZatcaEnvironment:
    try:
        template = CERTIFICATE_TEMPLATE_NAMES[name]
    except KeyError:
        raise ValueError(f"Unknown ZATCA environment: {name!r}") from None
    return ZatcaEnvironment(name=name, base_url=settings.ZATCA_BASE_URLS[name], template_name=template)


def for_organization(organization) -> ZatcaEnvironment:
    return get_environment(organization.environment)
