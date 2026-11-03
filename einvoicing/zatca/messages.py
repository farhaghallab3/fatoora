"""Arabic wording (and "how to fix" hints) for the ZATCA validation messages we meet most often.

ZATCA answers in English only. For the API we return every warning / error as
``{code, category, message_en, message_ar, hint_en, hint_ar}``:

* ``message_en``  ZATCA's own text, never changed (the dashboard shows it in small grey type under the Arabic).
* ``message_ar``  an Arabic explanation from this table when the code is known, a generic pointer otherwise.
* ``hint_ar`` / ``hint_en``  a short "how to fix" for the codes below; empty for unknown codes.
"""

# The only sandbox VAT number ZATCA's developer portal certificate works with.
SANDBOX_TEST_VAT = "399999999900003"

# code -> (Arabic explanation, Arabic hint, English hint)
KNOWN: dict[str, tuple[str, str, str]] = {
    "certificate-permissions": (
        "الشهادة المستخدمة في التوقيع غير مخوّلة بإصدار فواتير لهذا الرقم الضريبي أو لهذا النوع من الفواتير.",
        f"تأكد أن الرقم الضريبي للمنشأة هو نفسه المرتبط بشهادة وحدة الفوترة، وأن نوع الفاتورة (قياسية أو مبسطة) مسموح لهذه الوحدة. "
        f"في بيئة التجربة (sandbox) يعمل الرقم الضريبي التجريبي {SANDBOX_TEST_VAT} فقط.",
        "Check that the company's VAT number is the one the billing unit's certificate was issued for, and that the invoice "
        f"type (standard or simplified) is allowed for this unit. In the sandbox only the test VAT number {SANDBOX_TEST_VAT} works.",
    ),
    "BR-KSA-F-13": (
        "معرّف البائع أو المشتري الآخر (مثل رقم السجل التجاري) غير صحيح: يجب أن يتكوّن السجل التجاري من 10 أرقام بالضبط.",
        "صحّح رقم السجل التجاري للمنشأة في الإعدادات، أو في بيانات المشتري داخل الفاتورة. يجب أن يكون 10 أرقام بلا مسافات أو رموز أو حروف.",
        "Correct the commercial registration number (CRN) in Settings, or in the buyer details of the invoice. It must be exactly "
        "10 digits, with no spaces, symbols or letters.",
    ),
    "invoiceHash_QRCODE_INVALID": (
        "هاش الفاتورة في رمز QR لا يطابق هاش الفاتورة.",
        "يحدث عادة عند تعديل ملف الفاتورة بعد توقيعها. لا تعدّل الملف الموقّع، وأرسله كما هو. إن تكرر الخطأ فتواصل مع الدعم الفني مع رقم الفاتورة.",
        "This usually happens when the invoice file was changed after it was signed. Send the signed file exactly as it is. "
        "If it keeps happening, contact support with the invoice number.",
    ),
    "BR-KSA-09": (
        "يجب أن يحتوي عنوان البائع على الرقم الإضافي واسم الشارع ورقم المبنى والرمز البريدي والمدينة والحي ورمز الدولة.",
        "أكمل عنوان المنشأة في الإعدادات: الشارع، رقم المبنى (4 أرقام)، الرقم الإضافي (4 أرقام)، الحي، المدينة، الرمز البريدي (5 أرقام).",
        "Complete the company address in Settings: street, building number (4 digits), additional number (4 digits), district, "
        "city and postal code (5 digits).",
    ),
    "BR-KSA-63": (
        "عنوان المشتري غير مطابق لمواصفات العنوان الوطني: رقم المبنى (4 أرقام) والرقم الإضافي (4 أرقام) والرمز البريدي (5 أرقام).",
        "راجع عنوان المشتري في الفاتورة وتأكد من أن رقم المبنى 4 أرقام والرقم الإضافي 4 أرقام والرمز البريدي 5 أرقام.",
        "Check the buyer's address on the invoice: building number must be 4 digits, additional number 4 digits and postal code 5 digits.",
    ),
    "BR-KSA-64": (
        "عنوان المشتري غير مطابق لمواصفات العنوان الوطني: رقم المبنى (4 أرقام) والرقم الإضافي (4 أرقام) والرمز البريدي (5 أرقام).",
        "راجع عنوان المشتري في الفاتورة وتأكد من أن رقم المبنى 4 أرقام والرقم الإضافي 4 أرقام والرمز البريدي 5 أرقام.",
        "Check the buyer's address on the invoice: building number must be 4 digits, additional number 4 digits and postal code 5 digits.",
    ),
    "BR-KSA-65": (
        "عنوان المشتري غير مطابق لمواصفات العنوان الوطني: رقم المبنى (4 أرقام) والرقم الإضافي (4 أرقام) والرمز البريدي (5 أرقام).",
        "راجع عنوان المشتري في الفاتورة وتأكد من أن رقم المبنى 4 أرقام والرقم الإضافي 4 أرقام والرمز البريدي 5 أرقام.",
        "Check the buyer's address on the invoice: building number must be 4 digits, additional number 4 digits and postal code 5 digits.",
    ),
    "BR-KSA-10": (
        "يجب أن يحتوي عنوان المشتري على الشارع والمدينة والرمز البريدي والمنطقة ورمز الدولة.",
        "أضف منطقة المشتري (مثل: منطقة الرياض) مع باقي عنوانه: الشارع والمدينة والرمز البريدي.",
        "Add the buyer's region (for example Riyadh Region) together with the rest of the address: street, city and postal code.",
    ),
    "BR-CUSTOM-VALIDATION-01": (
        "الرقم الضريبي للمشتري هو نفسه الرقم الضريبي للبائع. لا يمكن للمنشأة أن تصدر فاتورة لنفسها.",
        f"تأكد من الرقم الضريبي للمشتري. في بيئة التجربة لا تستخدم {SANDBOX_TEST_VAT} للمشتري لأنه رقم البائع نفسه؛ استخدم رقماً مختلفاً أو أصدر فاتورة مبسطة بلا مشتري.",
        f"Check the buyer's VAT number. In the sandbox do not use {SANDBOX_TEST_VAT} for the buyer, it is the seller's own number; "
        "use a different one, or issue a simplified invoice without a buyer.",
    ),
    "BR-KSA-36": (
        "إذا وُجد تاريخ نهاية التوريد فيجب أن يكون لاحقاً لتاريخ التوريد أو مساوياً له.",
        "صحّح تاريخ نهاية التوريد ليكون بعد تاريخ التوريد، أو احذفه إن لم تكن بحاجة إليه.",
        "Correct the supply end date so it is not before the supply date, or remove it if you do not need it.",
    ),
}

# Arabic-only entries without a hint (kept from before).
KNOWN_AR = {
    "invalid-invoice-hash": "قيمة هاش الفاتورة لا تطابق محتوى الفاتورة.",
    "invalid-pih": "هاش الفاتورة السابقة (PIH) غير صحيح.",
    "invoiceTotal_QRCODE_INVALID": "إجمالي الفاتورة في رمز QR لا يطابق إجمالي الفاتورة.",
    "invoiceTimeStamp_QRCODE_INVALID": "تاريخ ووقت الفاتورة في رمز QR لا يطابقان بيانات الفاتورة.",
    "INVOICE_SIGNATURE_VALUE_QRCODE_INVALID": "قيمة التوقيع في رمز QR لا تطابق توقيع الفاتورة.",
    "publicKey_QRCODE_INVALID": "المفتاح العام في رمز QR لا يطابق شهادة الفاتورة.",
    "CERTIFICATE_SIGNATURE_QRCODE_INVALID": "توقيع الشهادة في رمز QR غير صحيح.",
    "BR-CO-16": "المبلغ المستحق للدفع لا يساوي إجمالي الفاتورة شاملاً الضريبة مطروحاً منه المبلغ المدفوع.",
    "Duplicate-Invoice": "تم إرسال هذه الفاتورة إلى الهيئة من قبل.",
    "XSD_ZATCA_VALID": "المستند مطابق لمخطط UBL 2.1 حسب مواصفات الهيئة.",
}


def localize(items) -> list[dict]:
    """ZATCA message dicts -> [{code, category, message_en, message_ar, hint_en, hint_ar}] (also tolerates plain strings)."""
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            item = {"message": str(item)}
        code = str(item.get("code") or "")
        english = str(item.get("message") or "")
        hint_ar = hint_en = ""
        if code in KNOWN:
            arabic, hint_ar, hint_en = KNOWN[code]
        else:
            arabic = KNOWN_AR.get(code) or (
                f"رفضت الهيئة المستند أو نبّهت إلى الملاحظة ({code}). النص الإنجليزي من الهيئة: {english}" if code else english
            )
        result.append(
            {
                "code": code,
                "category": str(item.get("category") or ""),
                "message_en": english,
                "message_ar": arabic,
                "hint_en": hint_en,
                "hint_ar": hint_ar,
            }
        )
    return result
