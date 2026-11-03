"""Validate a signed invoice with ZATCA's own SDK (Java `fatoora` CLI), offline.

    python manage.py zatca_validate <invoice_uuid>

Writes the invoice's signed XML to a temp file and runs `fatoora -validate -invoice <file>`.
The SDK folder comes from the ZATCA_SDK_PATH setting (default ./zatca-sdk); both SDK layouts are
supported (see einvoicing/zatca/sdk.py). Java 11-14 must be installed. See README, "Local validation".
"""
import tempfile
import uuid as uuid_module
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from einvoicing.models import Invoice
from einvoicing.zatca import sdk, signing


class Command(BaseCommand):
    help = "Validate a signed invoice with the ZATCA SDK (fatoora -validate)."

    def add_arguments(self, parser):
        parser.add_argument("invoice_uuid")
        parser.add_argument("--timeout", type=int, default=180)

    def handle(self, *args, invoice_uuid, timeout, **options):
        try:
            invoice = Invoice.objects.get(uuid=uuid_module.UUID(invoice_uuid))
        except (ValueError, Invoice.DoesNotExist):
            raise CommandError(f"Invoice {invoice_uuid} not found.") from None
        if not invoice.xml_signed:
            raise CommandError("This invoice has no signed XML yet.")

        self.stdout.write("Self-check (our own verification of hash, signature and digests):")
        for key, value in signing.verify_signed_xml(invoice.xml_signed).items():
            self.stdout.write(f"  {key}: {value}")

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"{invoice.uuid}.xml"
            path.write_text(invoice.xml_signed, encoding="utf-8")
            self.stdout.write(f"Running: fatoora -validate -invoice {path}")
            try:
                result = sdk.run_fatoora("-validate", "-invoice", str(path), timeout=timeout, pih=invoice.pih)
            except sdk.SDKError as exc:
                raise CommandError(str(exc)) from None
        self.stdout.write(result.output)
        if result.returncode != 0:
            raise CommandError("fatoora exited with an error (see output above).")
        self.stdout.write(self.style.SUCCESS("fatoora finished. Check the output above for per-rule results."))
