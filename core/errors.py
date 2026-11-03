"""Bilingual (English / Arabic) error catalog.

Every API error is returned as {"code": ..., "message_en": ..., "message_ar": ...}.
Messages may contain {placeholders} filled from keyword arguments.
"""

CATALOG: dict[str, tuple[str, str]] = {
    # --- Generic / framework ---------------------------------------------------
    "error": ("An error occurred.", "حدث خطأ."),
    "validation_error": ("The request contains invalid data.", "يحتوي الطلب على بيانات غير صالحة."),
    "required": ("This field is required.", "هذا الحقل مطلوب."),
    "null": ("This field may not be null.", "لا يمكن أن يكون هذا الحقل فارغاً."),
    "blank": ("This field may not be blank.", "لا يمكن أن يكون هذا الحقل فارغاً."),
    "invalid": ("Invalid value.", "قيمة غير صالحة."),
    "invalid_choice": ("Invalid choice.", "اختيار غير صالح."),
    "max_length": ("Value is too long.", "القيمة أطول من الحد المسموح."),
    "min_length": ("Value is too short.", "القيمة أقصر من الحد المسموح."),
    "max_value": ("Value is too large.", "القيمة أكبر من الحد المسموح."),
    "min_value": ("Value is too small.", "القيمة أصغر من الحد المسموح."),
    "max_digits": ("Too many digits.", "عدد الأرقام أكثر من المسموح."),
    "max_decimal_places": ("Too many decimal places.", "عدد الخانات العشرية أكثر من المسموح."),
    "max_whole_digits": ("Too many digits before the decimal point.", "عدد الأرقام قبل الفاصلة العشرية أكثر من المسموح."),
    "not_a_list": ("Expected a list of items.", "يجب إرسال قائمة من العناصر."),
    "empty": ("This list may not be empty.", "لا يمكن أن تكون هذه القائمة فارغة."),
    "unique": ("This value is already in use.", "هذه القيمة مستخدمة مسبقاً."),
    "does_not_exist": ("Object does not exist.", "العنصر غير موجود."),
    "incorrect_type": ("Incorrect type.", "نوع البيانات غير صحيح."),
    "date": ("Invalid date.", "تاريخ غير صالح."),
    "parse_error": ("Malformed request.", "تنسيق الطلب غير صحيح."),
    "unsupported_media_type": ("Unsupported media type.", "نوع المحتوى غير مدعوم."),
    "method_not_allowed": ("Method not allowed.", "هذه الطريقة غير مسموح بها."),
    "not_found": ("Not found.", "غير موجود."),
    "throttled": ("Too many requests. Please try again later.", "عدد الطلبات كبير جداً. يرجى المحاولة لاحقاً."),
    "server_error": ("Internal server error.", "خطأ داخلي في الخادم."),
    # --- Auth --------------------------------------------------------------------
    "not_authenticated": ("Authentication credentials were not provided.", "لم يتم تقديم بيانات الاعتماد."),
    "authentication_failed": ("Authentication failed.", "فشل التحقق من الهوية."),
    "permission_denied": ("You do not have permission to perform this action.", "ليس لديك صلاحية لتنفيذ هذا الإجراء."),
    "no_active_account": ("No active account found with the given credentials.", "لا يوجد حساب نشط بهذه البيانات."),
    "token_not_valid": ("Token is invalid or expired.", "رمز الدخول غير صالح أو منتهي الصلاحية."),
    "invalid_api_key": ("Invalid or revoked API key.", "مفتاح API غير صالح أو تم إلغاؤه."),
    "malformed_api_key_header": (
        "Invalid Authorization header. Use: Api-Key <key>.",
        "ترويسة التفويض غير صالحة. استخدم: Api-Key <المفتاح>.",
    ),
    "organization_inactive": ("This organization is inactive.", "هذه المنشأة غير نشطة."),
    "no_organization": (
        "You are not a member of an active organization (or of the one requested).",
        "أنت لست عضواً في منشأة نشطة (أو في المنشأة المطلوبة).",
    ),
    "insufficient_role": (
        "Your role in this organization does not allow this action.",
        "دورك في هذه المنشأة لا يسمح بتنفيذ هذا الإجراء.",
    ),
    "dashboard_only": (
        "This endpoint is only available to dashboard users (JWT), not API keys.",
        "هذه الخدمة متاحة لمستخدمي لوحة التحكم فقط وليس لمفاتيح API.",
    ),
    "email_taken": ("A user with this email already exists.", "يوجد مستخدم مسجل بهذا البريد الإلكتروني."),
    "weak_password": ("{detail}", "كلمة المرور ضعيفة: {detail}"),
    # --- Field formats -----------------------------------------------------------
    "invalid_vat_number": (
        "VAT number must be 15 digits and start and end with 3.",
        "يجب أن يتكون الرقم الضريبي من 15 رقماً وأن يبدأ وينتهي بالرقم 3.",
    ),
    "invalid_crn": ("Commercial registration number must be 10 digits.", "يجب أن يتكون رقم السجل التجاري من 10 أرقام."),
    "invalid_building_number": ("Building number must be exactly 4 digits.", "يجب أن يتكون رقم المبنى من 4 أرقام."),
    "invalid_additional_number": (
        "Additional number (the 4 digits after the postal code in the national address) must be exactly 4 digits.",
        "يجب أن يتكون الرقم الإضافي (4 أرقام بعد الرمز البريدي في العنوان الوطني) من 4 أرقام.",
    ),
    "invalid_postal_code": ("Postal code must be exactly 5 digits.", "يجب أن يتكون الرمز البريدي من 5 أرقام."),
    "invalid_country_code": (
        "Country code must be a 2-letter ISO 3166-1 code, e.g. SA.",
        "يجب أن يكون رمز الدولة مكوناً من حرفين حسب معيار ISO 3166-1، مثل SA.",
    ),
    # --- Invoices ----------------------------------------------------------------
    "total_mismatch": (
        "{field} does not match the server calculation: expected {expected}, received {received}.",
        "قيمة {field} لا تطابق حساب النظام: المتوقع {expected}، والمستلم {received}.",
    ),
    "line_total_mismatch": (
        "Line {line}: {field} does not match the server calculation: expected {expected}, received {received}.",
        "البند {line}: قيمة {field} لا تطابق حساب النظام: المتوقع {expected}، والمستلم {received}.",
    ),
    "buyer_required": (
        "Standard (B2B) invoices require buyer details.",
        "الفواتير الضريبية (بين المنشآت) تتطلب بيانات المشتري.",
    ),
    "buyer_field_required": (
        "Standard (B2B) invoices require the buyer {field}.",
        "الفواتير الضريبية (بين المنشآت) تتطلب حقل {field} للمشتري.",
    ),
    "billing_reference_required": (
        "Credit and debit notes require billing_reference (the original invoice number).",
        "الإشعارات الدائنة والمدينة تتطلب مرجع الفاتورة الأصلية (billing_reference).",
    ),
    "instruction_note_required": (
        "Credit and debit notes require instruction_note (the reason for the note).",
        "الإشعارات الدائنة والمدينة تتطلب ذكر سبب الإصدار (instruction_note).",
    ),
    "exemption_reason_required": (
        "Tax category {category} requires exemption_reason_code and exemption_reason_text.",
        "فئة الضريبة {category} تتطلب رمز ونص سبب الإعفاء (exemption_reason_code و exemption_reason_text).",
    ),
    "exemption_reason_not_allowed": (
        "Exemption reasons are only allowed for tax categories Z, E and O.",
        "أسباب الإعفاء مسموحة فقط لفئات الضريبة Z و E و O.",
    ),
    "invalid_exemption_reason_code": (
        "Exemption reason code {code} is not valid for tax category {category}.",
        "رمز سبب الإعفاء {code} غير صالح لفئة الضريبة {category}.",
    ),
    "invalid_tax_percent": (
        "Tax category {category} requires a tax percent of {expected}.",
        "فئة الضريبة {category} تتطلب نسبة ضريبة قدرها {expected}.",
    ),
    "discount_exceeds_amount": (
        "Line discount cannot exceed quantity x unit price.",
        "لا يمكن أن يتجاوز خصم البند قيمة الكمية مضروبة في سعر الوحدة.",
    ),
    "allowance_multiple_categories": (
        "A document-level allowance is only supported when all lines share one tax category and percent.",
        "الخصم على مستوى الفاتورة مدعوم فقط عندما تكون جميع البنود بنفس فئة ونسبة الضريبة.",
    ),
    "allowance_exceeds_amount": (
        "allowance_total cannot exceed the sum of line amounts.",
        "لا يمكن أن يتجاوز إجمالي الخصم مجموع قيم البنود.",
    ),
    "egs_unit_not_found": (
        "EGS unit not found for this organization.",
        "وحدة الفوترة (EGS) غير موجودة لهذه المنشأة.",
    ),
    "egs_unit_required": (
        "This organization has several EGS units; send egs_unit_id to choose one.",
        "لدى هذه المنشأة أكثر من وحدة فوترة (EGS)؛ يرجى إرسال egs_unit_id لتحديد إحداها.",
    ),
    "no_egs_unit": (
        "This organization has no active EGS unit. Create one first.",
        "لا توجد وحدة فوترة (EGS) نشطة لهذه المنشأة. يرجى إنشاء وحدة أولاً.",
    ),
    "egs_unit_invoice_type": (
        "This EGS unit is not allowed to issue {invoice_type} invoices.",
        "وحدة الفوترة هذه غير مسموح لها بإصدار فواتير من نوع {invoice_type}.",
    ),
    "egs_unit_in_use": (
        "This EGS unit has invoices and cannot be deleted. Deactivate it instead.",
        "لا يمكن حذف وحدة الفوترة لوجود فواتير مرتبطة بها. يمكنك تعطيلها بدلاً من ذلك.",
    ),
    # --- ZATCA onboarding --------------------------------------------------------
    "invalid_otp": (
        "The OTP must be exactly 6 digits.",
        "يجب أن يتكون رمز التحقق (OTP) من 6 أرقام.",
    ),
    "otp_required": (
        "An OTP from the Fatoora portal is required for this environment.",
        "يلزم إدخال رمز التحقق (OTP) من بوابة فاتورة لهذه البيئة.",
    ),
    "onboarding_in_progress": (
        "Onboarding is already running for this EGS unit. Try again in a moment.",
        "عملية الربط جارية حالياً لوحدة الفوترة هذه. يرجى المحاولة بعد قليل.",
    ),
    "onboarding_invalid_state": (
        "Generate a CSR before requesting a compliance CSID (current status: {status}).",
        "يجب إنشاء طلب توقيع الشهادة (CSR) قبل طلب شهادة الامتثال (الحالة الحالية: {status}).",
    ),
    "production_csid_exists": (
        "This EGS unit already has a production CSID. Pass force=true to generate a new CSR anyway.",
        "لدى وحدة الفوترة هذه شهادة إنتاج (CSID) بالفعل. أرسل force=true لإنشاء طلب توقيع جديد على أي حال.",
    ),
    "egs_unit_inactive": (
        "This EGS unit is inactive.",
        "وحدة الفوترة هذه غير نشطة.",
    ),
    "vat_group_tin_required": (
        "This company's VAT number belongs to a VAT group (the 11th digit is 1). Enter the 10-digit tax "
        "identification number (TIN) of the group member that uses this billing unit, then try again.",
        "الرقم الضريبي لهذه المنشأة يخص مجموعة ضريبية (الرقم الحادي عشر هو 1). أدخل رقم التعريف الضريبي المكوّن من "
        "10 أرقام للعضو في المجموعة الذي يستخدم وحدة الفوترة هذه، ثم أعد المحاولة.",
    ),
    "demo_not_available": (
        "Test invoices can only be sent in the sandbox and simulation environments, never in production.",
        "الفواتير التجريبية متاحة في بيئتي التجربة والمحاكاة فقط، وليس في بيئة الإنتاج.",
    ),
    "vat_locked": (
        "The VAT number is tied to the company's ZATCA certificate and cannot be changed outside the sandbox. "
        "Contact support if it was entered wrongly.",
        "الرقم الضريبي مرتبط بشهادة المنشأة لدى الهيئة ولا يمكن تغييره خارج بيئة التجربة. تواصل مع الدعم إذا أُدخل خطأً.",
    ),
    "vat_group_tin_field_required": (
        "This company is part of a VAT group: enter the 10-digit tax identification number (TIN) of the group member.",
        "هذه المنشأة ضمن مجموعة ضريبية: أدخل رقم التعريف الضريبي (10 أرقام) للعضو في المجموعة.",
    ),
    "csr_value_missing": (
        "A value required for the ZATCA certificate request is missing: {field}.",
        "قيمة مطلوبة لطلب شهادة هيئة الزكاة والضريبة والجمارك مفقودة: {field}.",
    ),
    "csr_value_too_long": (
        "{field} is too long for the ZATCA certificate request (maximum {max} bytes; Arabic letters take 2 bytes).",
        "قيمة {field} أطول من المسموح في طلب شهادة الهيئة (الحد الأقصى {max} بايت؛ الحرف العربي يأخذ 2 بايت).",
    ),
    "invalid_private_key": (
        "The stored private key for this EGS unit is not a valid secp256k1 key.",
        "المفتاح الخاص المخزن لوحدة الفوترة هذه ليس مفتاح secp256k1 صالحاً.",
    ),
    "zatca_invalid_otp": (
        "ZATCA rejected the OTP. Generate a new OTP in the Fatoora portal and try again. ({detail})",
        "رفضت هيئة الزكاة والضريبة والجمارك رمز التحقق. يرجى إنشاء رمز جديد من بوابة فاتورة والمحاولة مرة أخرى. ({detail})",
    ),
    "zatca_invalid_csr": (
        "ZATCA rejected the certificate signing request (CSR). Check the organization and EGS unit details. ({detail})",
        "رفضت هيئة الزكاة والضريبة والجمارك طلب توقيع الشهادة (CSR). يرجى مراجعة بيانات المنشأة ووحدة الفوترة. ({detail})",
    ),
    "zatca_unauthorized": (
        "ZATCA did not accept our credentials for this request. ({detail})",
        "لم تقبل هيئة الزكاة والضريبة والجمارك بيانات الاعتماد لهذا الطلب. ({detail})",
    ),
    "zatca_rejected": (
        "ZATCA rejected the request. ({detail})",
        "رفضت هيئة الزكاة والضريبة والجمارك الطلب. ({detail})",
    ),
    "zatca_unavailable": (
        "ZATCA is not reachable right now. Please try again later.",
        "تعذر الاتصال بهيئة الزكاة والضريبة والجمارك حالياً. يرجى المحاولة لاحقاً.",
    ),
    "zatca_invalid_response": (
        "ZATCA returned an unexpected response.",
        "أعادت هيئة الزكاة والضريبة والجمارك استجابة غير متوقعة.",
    ),
    # --- Compliance checks, production CSID, signing --------------------------------
    "compliance_csid_required": (
        "Obtain a Compliance CSID before running the compliance checks (current status: {status}).",
        "يجب الحصول على شهادة الامتثال (Compliance CSID) قبل تشغيل فحوصات الامتثال (الحالة الحالية: {status}).",
    ),
    "compliance_checks_required": (
        "The compliance checks must pass before requesting the Production CSID (current status: {status}).",
        "يجب اجتياز فحوصات الامتثال قبل طلب شهادة الإنتاج (الحالة الحالية: {status}).",
    ),
    "compliance_checks_failed": (
        "ZATCA rejected at least one sample document. See `results` for ZATCA's messages.",
        "رفضت الهيئة مستنداً تجريبياً واحداً على الأقل. راجع `results` لمعرفة رسائل الهيئة.",
    ),
    "compliance_sample_failed": (
        "A sample document could not be generated or signed. ({detail})",
        "تعذر إنشاء أو توقيع مستند تجريبي. ({detail})",
    ),
    "egs_unit_not_onboarded": (
        "This EGS unit has not finished ZATCA onboarding (no Production CSID). Complete onboarding first.",
        "لم تكتمل عملية ربط وحدة الفوترة بهيئة الزكاة والضريبة والجمارك (لا توجد شهادة إنتاج). أكمل الربط أولاً.",
    ),
    "invoice_not_signable": (
        "Only validated invoices can be signed (current status: {status}).",
        "يمكن توقيع الفواتير المعتمدة (validated) فقط (الحالة الحالية: {status}).",
    ),
    "xml_build_failed": (
        "The invoice cannot be converted to ZATCA XML. ({detail})",
        "تعذر تحويل الفاتورة إلى صيغة XML المعتمدة من الهيئة. ({detail})",
    ),
    "signing_failed": (
        "Signing the invoice failed. Nothing was consumed from the invoice counter; try again or contact support.",
        "فشل توقيع الفاتورة. لم يتم استهلاك أي رقم من عداد الفواتير؛ حاول مرة أخرى أو تواصل مع الدعم.",
    ),
    "invoice_not_submittable": (
        "Only signed invoices can be submitted to ZATCA (current status: {status}). Sign it first.",
        "يمكن إرسال الفواتير الموقعة فقط إلى الهيئة (الحالة الحالية: {status}). يرجى توقيعها أولاً.",
    ),
    "invoice_in_error": (
        "This invoice is in error after failed attempts. Use the retry endpoint (owner/admin).",
        "الفاتورة في حالة خطأ بعد محاولات فاشلة. استخدم نقطة إعادة المحاولة (المالك/المسؤول).",
    ),
    "invoice_not_retryable": (
        "Only invoices in error can be retried (current status: {status}). A rejected invoice must be corrected "
        "and issued again as a new document.",
        "يمكن إعادة محاولة الفواتير في حالة الخطأ فقط (الحالة الحالية: {status}). الفاتورة المرفوضة يجب تصحيحها وإصدارها كمستند جديد.",
    ),
    "queue_paused": (
        "This EGS unit's submission queue is paused because ZATCA did not accept its credentials. "
        "Renew the production CSID or resume the queue first.",
        "تم إيقاف قائمة الإرسال لوحدة الفوترة هذه لأن الهيئة لم تقبل بيانات الاعتماد. جدّد شهادة الإنتاج أو استأنف القائمة أولاً.",
    ),
    "invoice_not_cleared": (
        "This invoice has no cleared XML (only standard invoices that ZATCA cleared have one).",
        "لا يوجد XML معتمد لهذه الفاتورة (فقط الفواتير الضريبية التي اعتمدتها الهيئة).",
    ),
    "submission_retries_exhausted": (
        "ZATCA could not be reached after {attempts} attempts ({detail}). The signed invoice is kept unchanged; "
        "retry it later.",
        "تعذر الوصول إلى الهيئة بعد {attempts} محاولات ({detail}). الفاتورة الموقعة محفوظة دون تغيير؛ أعد المحاولة لاحقاً.",
    ),
    "submission_unexpected_response": (
        "ZATCA answered in an unexpected way ({detail}). The signed invoice is kept unchanged.",
        "أعادت الهيئة استجابة غير متوقعة ({detail}). الفاتورة الموقعة محفوظة دون تغيير.",
    ),
    "webhook_url_invalid": ("{detail}", "عنوان الويب هوك غير صالح."),
    "invalid_webhook_event": (
        "Unknown webhook event: {event}.",
        "حدث ويب هوك غير معروف: {event}.",
    ),
    # --- Plans and limits ----------------------------------------------------------
    "quota_exceeded": (
        "Your plan's invoice quota for {period} is used up ({used} of {quota}). New invoices cannot be signed until "
        "next month or an upgrade. Invoices that are already signed are still sent to ZATCA as usual.",
        "استُهلكت حصة الفواتير في باقتك لشهر {period} ({used} من {quota}). لا يمكن توقيع فواتير جديدة حتى الشهر القادم "
        "أو ترقية الباقة. الفواتير الموقّعة سابقاً تُرسل إلى الهيئة كالمعتاد.",
    ),
    "subscription_inactive": (
        "The production environment needs an active paid subscription, and yours is not active (expired or not "
        "activated yet). Contact sales to renew. Invoices that are already signed are still sent to ZATCA.",
        "بيئة الإنتاج تتطلب اشتراكاً مدفوعاً فعّالاً، واشتراكك غير فعّال (منتهٍ أو لم يُفعَّل بعد). تواصل مع المبيعات "
        "للتجديد. الفواتير الموقّعة سابقاً تُرسل إلى الهيئة كالمعتاد.",
    ),
    "production_requires_plan": (
        "Switching to the production environment requires an active paid plan. Upgrade your plan first.",
        "الانتقال إلى بيئة الإنتاج يتطلب باقة مدفوعة فعّالة. قم بترقية الباقة أولاً.",
    ),
    "plan_limit_egs_units": (
        "Your plan allows {max} EGS unit(s) and you already have {used}. Upgrade to add more.",
        "باقتك تسمح بـ {max} وحدة فوترة ولديك {used} حالياً. قم بترقية الباقة لإضافة المزيد.",
    ),
    "plan_limit_api_keys": (
        "Your plan allows {max} active API key(s) and you already have {used}. Revoke one or upgrade.",
        "باقتك تسمح بـ {max} مفتاح API فعّال ولديك {used} حالياً. ألغِ مفتاحاً أو قم بترقية الباقة.",
    ),
    "plan_limit_webhooks": (
        "Your plan allows {max} webhook(s) and you already have {used}. Delete one or upgrade.",
        "باقتك تسمح بـ {max} ويب هوك ولديك {used} حالياً. احذف واحداً أو قم بترقية الباقة.",
    ),
    "invoice_not_signed": (
        "This invoice has not been signed yet.",
        "لم يتم توقيع هذه الفاتورة بعد.",
    ),
}


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def bilingual(code: str, /, message_en: str | None = None, **params) -> dict:
    """Build {"code", "message_en", "message_ar"} for a catalog code.

    message_en overrides the English text (used for framework messages that carry details);
    unknown codes fall back to the generic Arabic message.
    """
    en, ar = CATALOG.get(code, (None, None))
    if en is None:
        en, ar = message_en or CATALOG["error"][0], CATALOG["error"][1]
    elif message_en and code not in _CATALOG_TEXT_WINS:
        en = message_en
    values = _SafeDict({k: v for k, v in params.items()})
    return {"code": code, "message_en": en.format_map(values), "message_ar": ar.format_map(values)}


# Codes whose catalog English should be used even when a framework message is available.
_CATALOG_TEXT_WINS = {
    "invalid_vat_number",
    "invalid_crn",
    "invalid_building_number",
    "invalid_additional_number",
    "invalid_postal_code",
    "invalid_country_code",
    "no_active_account",
    "token_not_valid",
}
