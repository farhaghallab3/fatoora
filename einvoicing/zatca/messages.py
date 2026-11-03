"""Arabic wording for the ZATCA validation messages we meet most often.

ZATCA answers in English only. For the API we return every warning / error as
``{code, category, message_en, message_ar}``: `message_en` is ZATCA's own text, `message_ar` comes from this table
when we know the code and is a generic pointer otherwise (so clients can always show Arabic, and the code is there to look up).
"""

KNOWN_AR = {
    "invalid-invoice-hash": "قيمة هاش الفاتورة لا تطابق محتوى الفاتورة.",
    "invalid-pih": "هاش الفاتورة السابقة (PIH) غير صحيح.",
    "invoiceHash_QRCODE_INVALID": "هاش الفاتورة في رمز QR لا يطابق هاش الفاتورة.",
    "invoiceTotal_QRCODE_INVALID": "إجمالي الفاتورة في رمز QR لا يطابق إجمالي الفاتورة.",
    "invoiceTimeStamp_QRCODE_INVALID": "تاريخ ووقت الفاتورة في رمز QR لا يطابقان بيانات الفاتورة.",
    "INVOICE_SIGNATURE_VALUE_QRCODE_INVALID": "قيمة التوقيع في رمز QR لا تطابق توقيع الفاتورة.",
    "publicKey_QRCODE_INVALID": "المفتاح العام في رمز QR لا يطابق شهادة الفاتورة.",
    "CERTIFICATE_SIGNATURE_QRCODE_INVALID": "توقيع الشهادة في رمز QR غير صحيح.",
    "BR-CO-16": "المبلغ المستحق للدفع لا يساوي إجمالي الفاتورة شاملاً الضريبة مطروحاً منه المبلغ المدفوع.",
    "BR-KSA-09": "يجب أن يحتوي عنوان البائع على الرقم الإضافي واسم الشارع ورقم المبنى والرمز البريدي والمدينة والحي ورمز الدولة.",
    "BR-KSA-10": "يجب أن يحتوي عنوان المشتري على الشارع والمدينة والرمز البريدي والمنطقة ورمز الدولة.",
    "BR-KSA-36": "إذا وُجد تاريخ نهاية التوريد فيجب أن يكون لاحقاً لتاريخ التوريد.",
    "Duplicate-Invoice": "تم إرسال هذه الفاتورة إلى الهيئة من قبل.",
    "XSD_ZATCA_VALID": "المستند مطابق لمخطط UBL 2.1 حسب مواصفات الهيئة.",
}


def localize(items) -> list[dict]:
    """ZATCA message dicts -> [{code, category, message_en, message_ar}] (also tolerates plain strings)."""
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            item = {"message": str(item)}
        code = str(item.get("code") or "")
        english = str(item.get("message") or "")
        arabic = KNOWN_AR.get(code) or (
            f"رفضت الهيئة المستند أو نبّهت إلى الملاحظة ({code}). النص الإنجليزي من الهيئة: {english}" if code else english
        )
        result.append({"code": code, "category": str(item.get("category") or ""), "message_en": english, "message_ar": arabic})
    return result
