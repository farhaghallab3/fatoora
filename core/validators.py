from django.core.validators import RegexValidator

vat_number_validator = RegexValidator(
    regex=r"^3[0-9]{13}3$",
    message="VAT number must be 15 digits and start and end with 3.",
    code="invalid_vat_number",
)

crn_validator = RegexValidator(
    regex=r"^[0-9]{10}$",
    message="Commercial registration number must be 10 digits.",
    code="invalid_crn",
)

building_number_validator = RegexValidator(
    regex=r"^[0-9]{4}$",
    message="Building number must be exactly 4 digits.",
    code="invalid_building_number",
)

additional_number_validator = RegexValidator(
    regex=r"^[0-9]{4}$",
    message="Additional number must be exactly 4 digits.",
    code="invalid_additional_number",
)

postal_code_validator = RegexValidator(
    regex=r"^[0-9]{5}$",
    message="Postal code must be exactly 5 digits.",
    code="invalid_postal_code",
)

country_code_validator = RegexValidator(
    regex=r"^[A-Z]{2}$",
    message="Country code must be a 2-letter ISO 3166-1 code, e.g. SA.",
    code="invalid_country_code",
)
