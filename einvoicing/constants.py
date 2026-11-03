import base64
import hashlib
from decimal import Decimal

# ZATCA's initial Previous Invoice Hash (PIH) for the first invoice of an EGS unit:
# base64 of the hex SHA-256 digest of the string "0". This is the exact value ZATCA's
# SDK and docs use ("NWZlY2ViNjZm...").
INITIAL_PIH = base64.b64encode(hashlib.sha256(b"0").hexdigest().encode()).decode()

STANDARD_VAT_RATE = Decimal("15.00")

# Allowed tax percent per category.
TAX_PERCENT_BY_CATEGORY = {
    "S": STANDARD_VAT_RATE,
    "Z": Decimal("0.00"),
    "E": Decimal("0.00"),
    "O": Decimal("0.00"),
}

# ZATCA exemption reason codes (VATEX) valid for each category.
EXEMPTION_REASON_CODES = {
    "E": {"VATEX-SA-29", "VATEX-SA-29-7", "VATEX-SA-30"},
    "Z": {
        "VATEX-SA-32",
        "VATEX-SA-33",
        "VATEX-SA-34-1",
        "VATEX-SA-34-2",
        "VATEX-SA-34-3",
        "VATEX-SA-34-4",
        "VATEX-SA-34-5",
        "VATEX-SA-35",
        "VATEX-SA-36",
        "VATEX-SA-EDU",
        "VATEX-SA-HEA",
        "VATEX-SA-MLTRY",
    },
    "O": {"VATEX-SA-OOS"},
}
