"""Run ZATCA onboarding for one EGS unit from the command line.

    python manage.py zatca_onboard <egs_unit_id> --otp 123345          # CSR + Compliance CSID
    python manage.py zatca_onboard <egs_unit_id> --otp 123345 --full   # ... + compliance checks + Production CSID

For sandbox organizations --otp defaults to ZATCA_SANDBOX_OTP. Secrets are never printed.
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from einvoicing.models import EGSUnit
from einvoicing.services import onboarding


class Command(BaseCommand):
    help = "Generate the CSR for an EGS unit and request its Compliance CSID from ZATCA (--full: complete onboarding)."

    def add_arguments(self, parser):
        parser.add_argument("egs_unit_id", type=int)
        parser.add_argument("--otp", help="6-digit OTP from the Fatoora portal (sandbox: defaults to ZATCA_SANDBOX_OTP).")
        parser.add_argument("--force", action="store_true", help="Regenerate the CSR even if a production CSID exists.")
        parser.add_argument("--skip-csr", action="store_true", help="Reuse the existing CSR (status must allow it).")
        parser.add_argument(
            "--full",
            action="store_true",
            help="Also run the compliance checks and obtain the Production CSID (completes onboarding).",
        )

    def handle(self, *args, egs_unit_id, otp, force, skip_csr, full, **options):
        try:
            unit = EGSUnit.objects.select_related("organization").get(pk=egs_unit_id)
        except EGSUnit.DoesNotExist:
            raise CommandError(f"EGS unit {egs_unit_id} does not exist.") from None

        org = unit.organization
        if not otp:
            if org.environment != "sandbox":
                raise CommandError("--otp is required outside the sandbox environment.")
            otp = settings.ZATCA_SANDBOX_OTP
        self.stdout.write(f"EGS unit {unit.pk} '{unit.name}' of {org.name} ({org.vat_number}), environment {org.environment}")

        try:
            if not skip_csr:
                unit = onboarding.generate_csr(unit, force=force)
                self.stdout.write(self.style.SUCCESS(f"CSR generated (CN={unit.common_name})."))
                self.stdout.write(unit.csr)
            unit = onboarding.obtain_compliance_csid(unit, otp)
        except onboarding.OnboardingError as exc:
            self.stderr.write(json.dumps(exc.payload, ensure_ascii=False, indent=2))
            raise CommandError(f"Onboarding failed: {exc.code}") from None

        info = onboarding.certificate_info(unit) or {}
        self.stdout.write(self.style.SUCCESS("Compliance CSID issued."))
        self.stdout.write(f"  status:                {unit.onboarding_status}")
        self.stdout.write(f"  compliance requestID:  {unit.compliance_request_id}")
        self.stdout.write(f"  certificate serial:    {info.get('serial_number')}")
        self.stdout.write(f"  certificate issuer:    {info.get('issuer')}")
        self.stdout.write(f"  certificate subject:   {info.get('subject')}")
        self.stdout.write(f"  certificate expires:   {unit.certificate_expires_at}")
        self._print_last_log(unit, "compliance_csid")

        if not full:
            return

        try:
            outcome = onboarding.run_compliance_checks(unit)
        except onboarding.OnboardingError as exc:
            self.stderr.write(json.dumps(exc.payload, ensure_ascii=False, indent=2))
            raise CommandError(f"Compliance checks failed: {exc.code}") from None
        self.stdout.write(self.style.SUCCESS(f"Compliance checks passed ({len(outcome['results'])} documents)."))
        for result in outcome["results"]:
            self.stdout.write(f"  {result['document']:<28} {result['status']:<8} warnings={len(result['warnings'])}")
            for warning in result["warnings"]:
                self.stdout.write(f"      warning: {json.dumps(warning, ensure_ascii=False)}")

        try:
            unit = onboarding.obtain_production_csid(unit)
        except onboarding.OnboardingError as exc:
            self.stderr.write(json.dumps(exc.payload, ensure_ascii=False, indent=2))
            raise CommandError(f"Production CSID failed: {exc.code}") from None
        info = onboarding.certificate_info(unit) or {}
        self.stdout.write(self.style.SUCCESS("Production CSID issued. Onboarding complete."))
        self.stdout.write(f"  status:                {unit.onboarding_status}")
        self.stdout.write(f"  onboarded at:          {unit.onboarded_at}")
        self.stdout.write(f"  certificate serial:    {info.get('serial_number')}")
        self.stdout.write(f"  certificate expires:   {unit.certificate_expires_at}")
        self._print_last_log(unit, "production_csid")

    def _print_last_log(self, unit, step):
        log = unit.onboarding_logs.filter(step=step).order_by("-created_at", "-id").first()
        if log is not None:
            self.stdout.write("  ZATCA response (secrets redacted):")
            self.stdout.write(json.dumps(log.response_body, ensure_ascii=False, indent=2))
