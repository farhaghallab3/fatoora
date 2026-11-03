"""The default plans. Seeded by migration 0002 and re-created by `ensure_default_plans()` when missing
(a transactional test run, or an operator who deleted one by mistake, flushes data-migration rows)."""
from decimal import Decimal

SANDBOX = "sandbox"
STARTER = "starter"
BUSINESS = "business"
PRO = "pro"

# price_sar_yearly = 10 x monthly (two months free).
DEFAULT_PLANS = [
    {
        "code": SANDBOX, "sort_order": 0, "name_ar": "التجريبية (مجانية)", "name_en": "Sandbox (free)",
        "monthly_invoice_quota": 200, "max_egs_units": 2, "max_api_keys": 3, "max_webhooks": 2,
        "price_sar_monthly": Decimal("0.00"), "price_sar_yearly": Decimal("0.00"),
    },
    {
        "code": STARTER, "sort_order": 1, "name_ar": "الأساسية", "name_en": "Starter",
        "monthly_invoice_quota": 500, "max_egs_units": 1, "max_api_keys": 5, "max_webhooks": 3,
        "price_sar_monthly": Decimal("99.00"), "price_sar_yearly": Decimal("990.00"),
    },
    {
        "code": BUSINESS, "sort_order": 2, "name_ar": "الأعمال", "name_en": "Business",
        "monthly_invoice_quota": 3000, "max_egs_units": 3, "max_api_keys": 10, "max_webhooks": 10,
        "price_sar_monthly": Decimal("249.00"), "price_sar_yearly": Decimal("2490.00"),
    },
    {
        "code": PRO, "sort_order": 3, "name_ar": "الاحترافية", "name_en": "Pro",
        "monthly_invoice_quota": 15000, "max_egs_units": 10, "max_api_keys": 25, "max_webhooks": 25,
        "price_sar_monthly": Decimal("599.00"), "price_sar_yearly": Decimal("5990.00"),
    },
]
