"""Responsive check of the whole dashboard with Playwright (Python).

For every page, at 360 / 390 / 414 (phones), 768 (tablet) and 1280 (desktop) px, in Arabic AND English:
  * takes a full-page screenshot,
  * asserts document.documentElement.scrollWidth <= window.innerWidth (no horizontal page scroll),
  * fails too when an element sticks out of the viewport (clipped content) and lists such elements - of the viewport without sitting inside their own horizontal scroll container.

The API is mocked with page.route (long names and values on purpose, to provoke overflow), so nothing else has to run
except the built dashboard served by `vite preview`:

    cd frontend
    VITE_API_BASE_URL=http://api.test npm run build
    npx vite preview --port 4173 --host 127.0.0.1 &
    python e2e/responsive_check.py [--out e2e/shots/after] [--widths 390] [--pages invoice-detail] [--langs en]

Exit code 1 when any page scrolls horizontally.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = "http://127.0.0.1:4173"
API = "http://api.test"
WIDTHS = [360, 390, 414, 768, 1280]
LANGS = ["en", "ar"]

LONG_ORG = "Al Ofuq Al Thahabi General Trading and Contracting Company Limited"
LONG_ORG_AR = "شركة الأفق الذهبي للتجارة والمقاولات العامة المحدودة"
ME_ORG = {"id": 1, "name": LONG_ORG, "name_ar": LONG_ORG_AR, "vat_number": "300000000000003", "environment": "simulation", "role": "owner", "can_write": True}
ME = {"user": {"id": 1, "email": "very.long.email.address.of.the.owner@al-ofuq-trading.example.com.sa", "first_name": "", "last_name": ""}, "organizations": [ME_ORG], "current_organization_id": 1}
ORG = {
    "id": 1, "name": LONG_ORG, "name_ar": LONG_ORG_AR, "vat_number": "300000000000003", "commercial_registration_number": "1010010000",
    "street": "King Fahd Road, Al Olaya District Tower B", "building_number": "1234", "additional_number": "5678", "city": "Riyadh", "district": "Al Olaya",
    "province": "Riyadh Region", "postal_code": "12345", "country_code": "SA", "short_address": "RRRD2929", "industry": "Wholesale trade", "environment": "simulation",
}
NOW = "2026-11-03T10:15:00Z"
STATE = {"environment": "simulation"}  # switched per page by run()


def page_of(items):
    return {"count": len(items), "next": None, "previous": None, "results": items}


def brief(i, status="rejected"):
    return {
        "uuid": f"u-{i}", "invoice_number": f"INV-2026-LONG-NUMBER-{i:06d}", "external_id": f"ERP-{i}", "invoice_type": "standard", "status": status,
        "payable_amount": "12345.67", "updated_at": NOW, "signed_at": NOW,
        "error": {"code": "zatca_rejected", "category": "KSA", "message_en": "The buyer VAT number is not valid for this invoice type, please check the buyer details", "message_ar": "رقم ضريبة المشتري غير صالح لهذا النوع من الفواتير، يرجى مراجعة بيانات المشتري"},
        "last_error": None,
    }


ZERO = {"draft": 0, "validated": 0, "signed": 2, "submitting": 1, "submitted": 0, "cleared": 40, "reported": 120, "rejected": 3, "error": 2, "total": 168}
STATS = {
    "generated_at": NOW, "counts": {"today": ZERO, "last_7_days": ZERO, "last_30_days": ZERO},
    "needs_attention": {"rejected_count": 3, "error_count": 2, "rejected": [brief(1), brief(2)], "error": [brief(3, "error")]},
    "reporting_deadline": {"threshold_hours": 20, "limit_hours": 24, "count": 1, "invoices": [brief(4, "signed")]},
    "certificates": [{"egs_unit_id": 1, "name": "Main branch cash register number one", "expires_at": "2026-12-01T00:00:00Z", "days_left": 28, "state": "expiring"}],
    "paused_queues": [{"egs_unit_id": 1, "name": "Main branch cash register number one", "reason": "credentials", "paused_at": NOW, "credentials_need_attention": True}],
    "egs_units": {"total": 2, "onboarded": 1},
}


def list_item(i, status):
    return {
        "uuid": f"u-{i}", "external_id": f"ERP-{i}", "invoice_number": f"INV-2026-LONG-NUMBER-{i:06d}", "invoice_type": "standard" if i % 2 else "simplified",
        "document_type": "invoice", "issue_date": "2026-11-02", "issue_time": "14:30:00", "currency": "SAR", "payable_amount": f"{1234.5 * i:.2f}", "tax_amount": f"{161 * i:.2f}",
        "status": status, "created_at": NOW, "updated_at": NOW,
    }


STATUSES = ["reported", "cleared", "submitting", "signed", "rejected", "error", "reported", "cleared"]
LINES = [
    {"line_number": n, "name": name, "quantity": "2.5", "unit_price": "1234.50", "discount": "10.00", "tax_category": "S", "tax_percent": "15.00",
     "line_extension_amount": "3076.25", "tax_amount": "461.44", "rounding_amount": "3537.69"}
    for n, name in enumerate(["Premium Arabic coffee beans roasted in small batches 1kg bag", "Disposable paper cups (large) carton of 1000", "Stainless steel espresso machine maintenance contract", "Delivery"], 1)
]
DETAIL = {
    **list_item(1, "rejected"), "buyer": {"name": "Buyer Trading Company With A Very Long Registered Name LLC", "vat_number": "399999999900003", "city": "Jeddah", "street": "Prince Sultan Street"},
    "line_extension_amount": "12305.00", "allowance_total": "40.00", "tax_exclusive_amount": "12265.00", "tax_inclusive_amount": "14104.75", "icv": 17,
    "invoice_hash": "k7J2pQ9xV3mLrT8wYb1nZcD4eFgH6iKoP0sUaXvBqNM=" * 2, "qr_code": "AQxBY21lIFRyYWRpbmc=" * 8, "cleared_qr_code": "", "signed_at": NOW,
    "submit_requested_at": NOW, "submit_disabled": False, "submitted_at": NOW, "zatca_status": "ERROR", "accepted_as_duplicate": False, "attempts": 2, "next_retry_at": None,
    "last_error": None,
    "zatca_warnings": [{"code": "BR-KSA-98", "category": "KSA", "message_en": "A warning with a fairly long explanation that has to wrap on a narrow screen", "message_ar": "تحذير بشرح طويل نسبياً يجب أن ينتقل إلى سطر جديد على الشاشة الضيقة"}],
    "zatca_errors": [{"code": "BR-KSA-17", "category": "KSA", "message_en": "The buyer VAT number is not valid for this invoice type, please check the buyer details", "message_ar": "رقم ضريبة المشتري غير صالح لهذا النوع من الفواتير، يرجى مراجعة بيانات المشتري"}],
    "links": {"self": f"{API}/api/v1/invoices/u-1/", "xml": f"{API}/api/v1/invoices/u-1/xml/", "cleared_xml": None},
    "lines": LINES,
    "submissions": [{"attempt_number": n, "endpoint": "reporting", "outcome": "rejected", "response_status_code": 400, "validation_status": "ERROR", "error_message": "BR-KSA-17: buyer VAT number invalid", "duration_ms": 812, "created_at": NOW} for n in (1, 2)],
}
UNIT = {
    "id": 1, "name": "Main branch cash register number one", "common_name": "TST-886431145-399999999900003", "serial_number": "1-FatooraConnect|2-1.0|3-ed22f1d8-e6a2-1118-9b58-d9a8f11e445f",
    "invoice_types": "both", "onboarding_status": "production_csid", "onboarding_error": None, "onboarded_at": NOW, "certificate_expires_at": "2027-11-01T00:00:00Z", "icv_counter": 17,
    "has_private_key": True, "has_compliance_csid": True, "has_production_csid": True, "credentials_need_attention": False, "queue_paused_at": None, "queue_pause_reason": "", "is_active": True, "created_at": NOW,
}
UNIT2 = {**UNIT, "id": 2, "name": "Second branch", "onboarding_status": "csr_generated", "has_production_csid": False, "has_compliance_csid": False, "onboarded_at": None, "certificate_expires_at": None, "queue_paused_at": NOW, "queue_pause_reason": "credentials"}
ONBOARDING = {
    "status": "compliance_csid", "has_csr": True, "has_compliance_csid": True, "has_production_csid": False, "certificate_expires_at": None, "onboarded_at": None, "last_error": None,
    "logs": [{"id": n, "step": "compliance_csid", "success": n % 2 == 0, "response_status_code": 200, "created_at": NOW} for n in range(1, 4)],
}
KEYS = [{"id": n, "name": f"Production ERP integration key number {n}", "mode": "live", "prefix": f"fc_live_{n}abcd", "is_active": True, "last_used_at": NOW, "created_at": NOW} for n in (1, 2)]
HOOKS = [{"id": 1, "url": "https://erp.al-ofuq-trading.example.com.sa/integrations/fatoora/webhooks/invoice-status-changed", "events": ["invoice.cleared", "invoice.rejected", "invoice.reporting_deadline_approaching", "usage.threshold"], "description": "Laravel ERP", "is_active": True, "created_at": NOW}]
DELIVERIES = [{"id": n, "event": "invoice.cleared", "status": "success", "attempt_count": 1, "response_status_code": 200, "error": "", "invoice_uuid": "ed22f1d8-e6a2-1118-9b58-d9a8f11e445f", "created_at": NOW, "delivered_at": NOW, "next_attempt_at": None} for n in (1, 2)]
PLANS = [
    {"code": c, "name_ar": ar, "name_en": en, "monthly_invoice_quota": q, "max_egs_units": u, "max_api_keys": 5, "max_webhooks": 3, "price_sar_monthly": p, "price_sar_yearly": str(int(p) * 10)}
    for c, ar, en, q, u, p in [("sandbox", "التجريبية", "Sandbox", 200, 2, "0"), ("starter", "الأساسية", "Starter", 500, 1, "99"), ("business", "الأعمال", "Business", 3000, 3, "249"), ("pro", "الاحترافية", "Pro", 15000, 10, "599")]
]
BILLING = {
    "plan": PLANS[0], "status": "active", "paid_active": False, "current_period_start": None, "period_end": None,
    "usage": {"period": "2026-11", "signed": 170, "quota": 200, "remaining": 30, "percent": 85, "resets_at": "2026-12-01T00:00:00+03:00"},
    "limits": {"egs_units": {"used": 2, "max": 2}, "api_keys": {"used": 2, "max": 5}, "webhooks": {"used": 1, "max": 3}}, "plans": PLANS, "sales_whatsapp_number": "966500000000",
}


def api_response(method: str, path: str, query: str):
    environment = STATE["environment"]
    if path == "/auth/me/":
        return {**ME, "organizations": [{**ME_ORG, "environment": environment}]}
    if path == "/organization/":
        return {**ORG, "environment": environment}
    if path == "/dashboard/stats/":
        return STATS
    if path == "/billing/":
        return BILLING
    if path == "/invoices/":
        return {**page_of([{**list_item(i, STATUSES[i - 1]), "is_demo": i in (1, 2)} for i in range(1, 9)]), "count": 120, "next": f"{API}/api/v1/invoices/?page=2"}
    if re.fullmatch(r"/invoices/[^/]+/", path):
        return DETAIL
    if path == "/egs-units/":
        return page_of([UNIT, UNIT2])
    if re.fullmatch(r"/egs-units/\d+/", path):
        return UNIT2
    if re.fullmatch(r"/egs-units/\d+/onboarding/", path):
        return ONBOARDING
    if path == "/api-keys/":
        if method == "POST":
            return {**KEYS[0], "id": 9, "key": "fc_live_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4Y5z6" * 1}
        return page_of(KEYS)
    if path == "/webhooks/":
        return page_of(HOOKS)
    if re.fullmatch(r"/webhooks/\d+/deliveries/", path):
        return page_of(DELIVERIES)
    return {}


def install_mocks(page: Page):
    def handle(route):
        request = route.request
        from urllib.parse import urlparse

        parsed = urlparse(request.url)
        path = parsed.path.removeprefix("/api/v1")
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers={"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"})
            return
        body = api_response(request.method, path, parsed.query)
        route.fulfill(status=201 if request.method == "POST" else 200, content_type="application/json", body=json.dumps(body), headers={"access-control-allow-origin": "*"})

    page.route(f"{API}/**", handle)


# --- Pages ------------------------------------------------------------------------------------------------------
def open_show_once(page: Page):
    page.get_by_role("button", name=re.compile(r"Create|إنشاء|New|جديد", re.I)).first.click()
    page.wait_for_timeout(300)
    page.locator("input[type=text], input:not([type])").first.fill("Production ERP key")
    page.get_by_role("dialog").get_by_role("button", name=re.compile(r"Create|إنشاء|Generate|توليد", re.I)).last.click()
    page.wait_for_timeout(500)


def open_webhook_modal(page: Page):
    page.get_by_role("button", name=re.compile(r"Add webhook|إضافة ويب هوك|Add your first|إضافة أول", re.I)).first.click()
    page.wait_for_timeout(400)


def open_demo_modal(page: Page, standard: bool = False):
    page.get_by_role("button", name=re.compile(r"Send test invoice|إرسال فاتورة تجريبية")).first.click()
    page.wait_for_timeout(500)
    if standard:
        page.get_by_role("dialog").locator("select").first.select_option("standard")
        page.wait_for_timeout(300)


def open_demo_modal_standard(page: Page):
    open_demo_modal(page, standard=True)


# name, path, authenticated, optional action after load, environment of the mocked organization
PAGES = [
    ("login", "/login", False, None),
    ("register", "/register", False, None),
    ("dashboard", "/", True, None),
    ("invoices", "/invoices", True, None),
    ("invoice-detail", "/invoices/u-1", True, None),
    ("units", "/units", True, None),
    ("onboarding", "/onboarding/2", True, None),
    ("api-keys", "/keys", True, None),
    ("api-keys-show-once", "/keys", True, open_show_once),
    ("webhooks", "/webhooks", True, None),
    ("webhooks-modal", "/webhooks", True, open_webhook_modal),
    ("docs", "/docs", True, None),
    ("billing", "/billing", True, None),
    ("settings", "/settings", True, None),
    # the sandbox VAT banner (text on top, button full width below on phones), the sandbox Settings form (VAT + CRN editable)
    ("dashboard-sandbox", "/", True, None, "sandbox"),
    ("onboarding-sandbox", "/onboarding/2", True, None, "sandbox"),
    ("settings-sandbox", "/settings", True, None, "sandbox"),
    ("invoices-sandbox", "/invoices", True, None, "sandbox"),
    # "Send test invoice": the modal for both invoice types
    ("demo-modal", "/invoices", True, open_demo_modal, "sandbox"),
    ("demo-modal-standard", "/invoices", True, open_demo_modal_standard, "sandbox"),
]

# Elements that stick out of the viewport and are NOT inside an element that scrolls horizontally by itself.
FIND_OVERFLOW = """() => {
  const vw = document.documentElement.clientWidth, out = [];
  const scrollsX = (el) => { const s = getComputedStyle(el); return ['auto', 'scroll'].includes(s.overflowX) && el.scrollWidth > el.clientWidth; };
  // Only a real horizontal scroller (auto / scroll) makes overflow legitimate. hidden / clip would just cut the content off.
  const insideScroller = (el) => { for (let p = el.parentElement; p; p = p.parentElement) if (['auto', 'scroll'].includes(getComputedStyle(p).overflowX) && p !== document.documentElement && p !== document.body) return true; return false; };
  for (const el of document.body.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (getComputedStyle(el).pointerEvents === 'none' && el.children.length === 0) continue; // decorative blobs, clipped on purpose
    const dir = getComputedStyle(document.documentElement).direction;
    const sticks = Math.round(r.right) > vw + 1 || Math.round(r.left) < -1;
    if (sticks && !insideScroller(el) && getComputedStyle(el).position !== 'fixed') {
      const tag = el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\\s+/).slice(0, 3).join('.') : '');
      out.push(`${tag} [${Math.round(r.left)}..${Math.round(r.right)}] w=${Math.round(r.width)}`);
    }
  }
  return out.slice(0, 6);
}"""


def run(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    rows: list[str] = []
    widths = [int(w) for w in args.widths.split(",")] if args.widths else WIDTHS
    langs = args.langs.split(",") if args.langs else LANGS
    pages = [p for p in PAGES if not args.pages or p[0] in args.pages.split(",")]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for lang in langs:
            for width in widths:
                height = 844 if width < 768 else 900
                context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1, has_touch=width < 768)  # no is_mobile: a mobile layout viewport grows with overflowing content and would hide the bug
                for name, path, authed, action, *env in pages:
                    STATE["environment"] = env[0] if env else "simulation"
                    context.add_init_script(
                        f"try {{ localStorage.setItem('fc_lang', '{lang}'); " + ("localStorage.setItem('fc_access','a'); localStorage.setItem('fc_refresh','r'); localStorage.setItem('fc_org','1');" if authed else "localStorage.removeItem('fc_access'); localStorage.removeItem('fc_refresh');") + " } catch (e) {}"
                    )
                    page = context.new_page()
                    install_mocks(page)
                    page.goto(f"{BASE}{path}", wait_until="networkidle")
                    page.wait_for_timeout(350)
                    if action:
                        try:
                            action(page)
                        except Exception as exc:  # noqa: BLE001
                            rows.append(f"  !! {name} {width} {lang}: modal action failed ({type(exc).__name__}: {str(exc)[:80]})")
                    metrics = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, bw: document.body.scrollWidth, iw: window.innerWidth })")
                    metrics["iw"] = width  # compare with the width we asked for, never with what the browser reports
                    sticking_out = page.evaluate(FIND_OVERFLOW)  # also catches content that is clipped instead of scrolled
                    ok = metrics["sw"] <= width and metrics["bw"] <= width and not sticking_out
                    shot = out / f"{name}_{width}_{lang}.png"
                    page.screenshot(path=str(shot), full_page=True)
                    status = "ok  " if ok else "FAIL"
                    line = f"{status} {name:20s} {width:5d}px {lang}  scrollWidth={metrics['sw']} body={metrics['bw']} inner={metrics['iw']}"
                    if not ok:
                        failures.append(line)
                        line += "\n       " + "\n       ".join(page.evaluate(FIND_OVERFLOW))
                    rows.append(line)
                    page.close()
                context.close()
        browser.close()
    print("\n".join(rows))
    print(f"\n{len(failures)} page(s) scroll horizontally." if failures else "\nAll pages fit: no horizontal page scroll.")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="e2e/shots/after")
    parser.add_argument("--widths", default="")
    parser.add_argument("--langs", default="")
    parser.add_argument("--pages", default="")
    sys.exit(run(parser.parse_args()))
