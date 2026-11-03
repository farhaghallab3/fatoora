# Fatoora Connect

Multi-tenant middleware API for Saudi **ZATCA Phase 2** e-invoicing. External systems (Laravel, .NET,
POS, Excel exports…) send invoice data as JSON; Fatoora Connect validates it and (in later phases)
signs it, generates the QR code and handles clearance/reporting with ZATCA on their behalf.

> **Phase 1:** project setup, models, auth, tenant isolation, invoice validation and CRUD.
> **Phase 2:** ZATCA EGS onboarding, first half: private key + CSR, Compliance CSID.
> **Phase 3:** UBL 2.1 XML, hash, XAdES signature, QR, ICV/PIH chain, compliance checks and Production CSID.
> **Phase 4:** clearance (standard / B2B) and reporting (simplified / B2C) through a Celery queue with safe
> retries, per-unit credential protection, cleared XML + ZATCA QR storage, beat jobs and signed webhooks.
> **Dashboard (this code):** a bilingual (Arabic RTL / English) React dashboard in `frontend/`: sign-up, an onboarding wizard,
> invoices, API keys, webhooks, developer docs and settings. See [Dashboard](#dashboard-frontend).

## Stack

Python 3.12 · Django 5.2 · Django REST Framework · PostgreSQL 16 · Celery + Redis
· django-environ · drf-spectacular · djangorestframework-simplejwt · cryptography (Fernet, EC keys, CSRs)
· httpx (ZATCA API) · lxml (UBL XML, C14N) · pytest + respx.

## Setup

```bash
# 1. Python environment
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 2. PostgreSQL + Redis (dev only)
docker compose up -d

# 3. Configuration
cp .env.example .env
#   - set DJANGO_SECRET_KEY
#   - set FIELD_ENCRYPTION_KEY (see below)

# 4. Database
python manage.py migrate
python manage.py createsuperuser          # optional, for /admin/

# 5. Run
python manage.py runserver                # API on http://localhost:8000
celery -A config worker -P solo -l info -Q zatca,default   # worker (see "Running the worker")
celery -A config beat -l info                               # periodic jobs, separate terminal
```

- OpenAPI docs (Swagger UI): http://localhost:8000/api/docs/
- Raw schema: http://localhost:8000/api/schema/
- Django admin: http://localhost:8000/admin/

Settings live in `config/settings/{base,dev,prod,test}.py`. `manage.py` defaults to `dev`;
`wsgi.py`/`asgi.py` default to `prod`. Override with `DJANGO_SETTINGS_MODULE`.

### Generating `FIELD_ENCRYPTION_KEY`

EGS private keys and CSID tokens/secrets are stored encrypted with Fernet
(`core.fields.EncryptedTextField`). Generate a key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put it in `.env` as `FIELD_ENCRYPTION_KEY=...`. **Back it up**: losing it makes the encrypted data
unreadable. To rotate, put the new key first and keep the old ones after it, comma-separated
(`FIELD_ENCRYPTION_KEY=new,old`); new writes use the first key, reads try all of them.
`manage.py check` fails if the key is missing or invalid.

### Running tests

Tests use PostgreSQL (pytest-django creates a throwaway `test_fatoora` database), so start
`docker compose up -d` first.

```bash
pytest
```

## Authentication

| Who | How | Can access |
|---|---|---|
| Dashboard users | `Authorization: Bearer <JWT access token>` (from `/api/v1/auth/login/`) | Everything in their organization. `viewer` role is read-only; `owner`/`admin` can write. |
| External systems | `Authorization: Api-Key fc_live_…` or `fc_test_…` | Invoices only (`/api/v1/invoices/`). |

Users who belong to several organizations choose one with the `X-Organization-ID` header
(default: their first membership). Every queryset is filtered by `request.organization`
through `tenants.mixins.OrganizationScopedMixin`, and it fails closed (no organization → no rows).

API keys are shown in full **only once**, in the response that creates them. Only a SHA-256 hash is
stored; `prefix` (e.g. `fc_test_AbCdEfGh`) identifies a key in the UI. Organizations in the
`production` environment get `fc_live_` keys by default, others `fc_test_` (override with `"mode"`).
`DELETE /api/v1/api-keys/{id}/` revokes a key (kept for audit, `is_active=false`).

## Endpoints (v1)

| Method | Path | Notes |
|---|---|---|
| POST | `/api/v1/auth/register/` | Creates user + organization + owner membership; returns JWT pair |
| POST | `/api/v1/auth/login/` | `{"email", "password"}` → `{"access", "refresh"}` |
| POST | `/api/v1/auth/refresh/` | `{"refresh"}` → `{"access"}` |
| GET / PATCH | `/api/v1/organization/` | Current organization (JWT only) |
| CRUD | `/api/v1/egs-units/` | EGS units (JWT only). Secrets are never returned; `has_private_key` etc. instead |
| POST / GET / DELETE | `/api/v1/api-keys/` | JWT only |
| POST | `/api/v1/invoices/` | Validate + save with status `validated`. Idempotent on `external_id` |
| GET | `/api/v1/invoices/` | Filters: `status`, `invoice_type`, `document_type`, `external_id`, `invoice_number`, `issue_date_from`, `issue_date_to` (YYYY-MM-DD), `search` (substring of number / external id / buyer name); paginated (50) |
| GET | `/api/v1/invoices/{uuid}/` | Full invoice with lines and submissions |
| POST | `/api/v1/egs-units/{id}/generate-csr/` | ZATCA onboarding step 1 (owner/admin). See below |
| POST | `/api/v1/egs-units/{id}/compliance-csid/` | ZATCA onboarding step 2, body `{"otp": "123456"}` (owner/admin) |
| POST | `/api/v1/egs-units/{id}/compliance-checks/` | Step 3: send signed sample documents to ZATCA (owner/admin) |
| POST | `/api/v1/egs-units/{id}/production-csid/` | Step 4: obtain the Production CSID, completes onboarding (owner/admin) |
| POST | `/api/v1/invoices/{uuid}/sign/` | Sign a validated invoice **and queue it for ZATCA** (API key or JWT; unit must be onboarded). Body `{"submit": false}` signs only. Returns `uuid, icv, invoice_hash, qr_code, status` |
| GET | `/api/v1/auth/me/` | The user, every organization they belong to with their role (`can_write`) and the one in use (JWT only) |
| GET | `/api/v1/dashboard/stats/` | Home dashboard numbers: counts by status (today / 7 / 30 days), rejected / error lists, 20 h reporting-deadline list, expiring certificates, paused queues (JWT; viewers may read) |
| GET | `/api/v1/invoices/{uuid}/xml/` | The signed XML (`application/xml`) |
| POST | `/api/v1/invoices/{uuid}/submit/` | Queue for ZATCA (signs first if still `validated`). `202` + current status; `200` if already cleared/reported |
| GET | `/api/v1/invoices/{uuid}/cleared-xml/` | ZATCA's stamped XML of a cleared standard invoice (`application/xml`) |
| POST | `/api/v1/invoices/{uuid}/retry/` | Re-open an invoice in `error` (JWT owner/admin only). Never for `rejected` |
| POST | `/api/v1/egs-units/{id}/resume-queue/` | Resume a queue paused by a 401 (owner/admin) |
| CRUD | `/api/v1/webhooks/` | Webhook endpoints (JWT owner/admin); `POST /api/v1/webhooks/{id}/test/` sends a test event |
| GET | `/api/v1/webhooks/{id}/deliveries/` | Delivery log of one endpoint, newest first, paginated (status, HTTP code, attempts) |
| GET | `/api/v1/egs-units/{id}/onboarding/` | Onboarding status, certificate, last error, last 20 steps (owner/admin) |

## Example: create an invoice

```bash
# 1. Register (returns an access token)
curl -s -X POST http://localhost:8000/api/v1/auth/register/ \
  -H 'Content-Type: application/json' \
  -d '{
    "email": "owner@acme.sa",
    "password": "S3cure-pass-123",
    "organization": {
      "name": "Acme Trading", "name_ar": "شركة أكمي للتجارة",
      "vat_number": "300000000000003", "commercial_registration_number": "1010010000",
      "street": "King Fahd Road", "building_number": "1234", "city": "Riyadh",
      "district": "Al Olaya", "postal_code": "12345"
    }
  }'

# 2. Create an EGS unit and an API key (dashboard JWT)
curl -s -X POST http://localhost:8000/api/v1/egs-units/ \
  -H "Authorization: Bearer $ACCESS" -H 'Content-Type: application/json' \
  -d '{"name": "Main POS", "invoice_types": "both"}'

curl -s -X POST http://localhost:8000/api/v1/api-keys/ \
  -H "Authorization: Bearer $ACCESS" -H 'Content-Type: application/json' \
  -d '{"name": "Laravel ERP"}'
# -> {"key": "fc_test_...", ...}   (save it, it is shown only once)

# 3. Send an invoice as the external system
curl -s -X POST http://localhost:8000/api/v1/invoices/ \
  -H "Authorization: Api-Key $API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
    "external_id": "POS-1001",
    "invoice_number": "INV-1001",
    "invoice_type": "simplified",
    "document_type": "invoice",
    "issue_date": "2026-11-02",
    "issue_time": "14:30:00",
    "currency": "SAR",
    "lines": [
      {"name": "Coffee", "quantity": "2", "unit_price": "10.00", "tax_category": "S"},
      {"name": "Paracetamol", "quantity": "1", "unit_price": "5.00", "tax_category": "Z",
       "exemption_reason_code": "VATEX-SA-35", "exemption_reason_text": "Medicines and medical equipment"}
    ],
    "line_extension_amount": "25.00",
    "tax_exclusive_amount": "25.00",
    "tax_amount": "3.00",
    "tax_inclusive_amount": "28.00",
    "payable_amount": "28.00"
  }'
```

`201 Created` returns the stored invoice (status `validated`). Sending the same `external_id` again
returns the original invoice with `200 OK` and the header `Idempotent-Replayed: true`.

Standard (B2B) invoices also need a `buyer` object (`name`, `vat_number`, `street`,
`building_number`, `city`, `district`, `postal_code`, optional `crn`, `country_code` default `SA`).
Credit/debit notes (`document_type` `credit_note` / `debit_note`) need `billing_reference` and
`instruction_note`. `egs_unit_id` is optional when the organization has one EGS unit that fits.

## Invoice validation rules

- All totals are recalculated server-side from the lines and compared with the client's totals
  (tolerance 0.01). Mismatches are rejected; the server's numbers are what is stored.
  - line amount = round(quantity × unit_price − discount, 2); line VAT = round(line amount × rate, 2)
  - document VAT = sum per (category, rate) of round(taxable × rate, 2)
  - `allowance_total` (document-level discount) is supported when all lines share one tax category.
- Tax category `S` must be 15%; `Z`, `E`, `O` are 0% and require `exemption_reason_code` +
  `exemption_reason_text` with a valid ZATCA VATEX code for that category.
- Saudi VAT numbers: 15 digits, starting and ending with 3. Building number 4 digits, postal code 5.

### Error format

Every error is bilingual:

```json
{
  "code": "validation_error",
  "message_en": "The request contains invalid data.",
  "message_ar": "يحتوي الطلب على بيانات غير صالحة.",
  "errors": {
    "tax_amount": [{
      "code": "total_mismatch",
      "message_en": "tax_amount does not match the server calculation: expected 3.00, received 4.00.",
      "message_ar": "قيمة tax_amount لا تطابق حساب النظام: المتوقع 3.00، والمستلم 4.00."
    }],
    "lines": {"0": {"exemption_reason_code": [{"code": "exemption_reason_required", "message_en": "...", "message_ar": "..."}]}}
  }
}
```

Non-validation errors (401, 403, 404, 409) have just `code`, `message_en` and `message_ar`.
The catalog of codes is in `core/errors.py`.

## ZATCA onboarding

Each EGS unit (POS, ERP instance, branch device) must be onboarded with ZATCA before it can sign
invoices. The flow:

```
 Fatoora portal          Fatoora Connect                              ZATCA API
 ──────────────          ───────────────                              ─────────
 1. Generate OTP  ─┐
                   │     2. POST /egs-units/{id}/generate-csr/
                   │        secp256k1 key (encrypted) + CSR
                   └──►  3. POST /egs-units/{id}/compliance-csid/ ───► POST /compliance  (OTP header)
                            stores Compliance CSID token + secret  ◄─── requestID, binarySecurityToken, secret
                         4. POST /egs-units/{id}/compliance-checks/ ───► POST /compliance/invoices  (x6)
                         5. POST /egs-units/{id}/production-csid/   ───► POST /production/csids
```

1. **OTP.** In the Fatoora portal (fatoora.zatca.gov.sa → *Onboard new solution unit/device*) the
   taxpayer generates a 6-digit OTP. It is valid for one hour. The developer-portal **sandbox** does not
   check the OTP; `123345` is the value ZATCA's docs use (configurable via `ZATCA_SANDBOX_OTP`).
2. **Generate CSR.** `POST /api/v1/egs-units/{id}/generate-csr/` (optional body `{"force": true}`)
   creates the private key if the unit has none (EC secp256k1, stored encrypted, never returned),
   builds the CSR and sets status `csr_generated`. The response contains the CSR PEM (public).
   Refused with `409 production_csid_exists` when the unit already has a production CSID, unless
   `force` is true. Regenerating clears an earlier compliance CSID.
3. **Compliance CSID.** `POST /api/v1/egs-units/{id}/compliance-csid/` with `{"otp": "123456"}`
   calls ZATCA. On success the token and secret are stored encrypted, the certificate PEM and expiry
   are saved, and status becomes `compliance_csid`. On failure the status becomes `failed`, the
   bilingual error is saved in `onboarding_error`, and the response is the bilingual error plus a
   `zatca` block with ZATCA's own status/code/message (400 for ZATCA rejections such as
   `zatca_invalid_otp` / `zatca_invalid_csr`, 502 for `zatca_unavailable`). Retrying is allowed
   while the CSR exists.
4. **Status.** `GET /api/v1/egs-units/{id}/onboarding/` shows the status, certificate details and
   expiry, last error, and the last 20 steps from `OnboardingLog` (secrets redacted).

All three endpoints are JWT-only and owner/admin-only (viewers get 403, API keys get 403
`dashboard_only`). Each step locks the EGS unit row (`SELECT … FOR UPDATE NOWAIT`); a second
concurrent request gets `409 onboarding_in_progress`.

### What goes into the CSR

| CSR field | Value |
|---|---|
| C | `Organization.country_code` (SA) |
| OU | EGS unit `name` (branch). For **VAT groups** (11th VAT digit is `1`): the member's 10-digit TIN from `EGSUnit.vat_group_member_tin` (required) |
| O | `Organization.name` |
| CN | `EGSUnit.common_name` (auto-filled as `<EGS_SOLUTION_NAME>-<id>-<VAT>` when blank) |
| 1.3.6.1.4.1.311.20.2 | Template name, DER PrintableString: `TSTZATCA-Code-Signing` (sandbox), `PREZATCA-Code-Signing` (simulation), `ZATCA-Code-Signing` (production) |
| SAN SN | EGS serial number `1-<solution>\|2-<model>\|3-<uuid>` |
| SAN UID | 15-digit VAT number |
| SAN title | Invoice types: `1100` both, `1000` standard only, `0100` simplified only |
| SAN registeredAddress | `Organization.short_address` (national address short code), else `city` |
| SAN businessCategory | `Organization.industry` (default `Other`) |

Every value must be at most 64 bytes (Arabic letters are 2 bytes each); longer values are refused
with `csr_value_too_long` before anything is sent to ZATCA.

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `ZATCA_SANDBOX_URL` | `https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal` | Base URL for `sandbox` organizations |
| `ZATCA_SIMULATION_URL` | `https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation` | Base URL for `simulation` |
| `ZATCA_PRODUCTION_URL` | `https://gw-fatoora.zatca.gov.sa/e-invoicing/core` | Base URL for `production` |
| `ZATCA_TIMEOUT` / `ZATCA_CONNECT_TIMEOUT` | `30` / `10` | Seconds |
| `ZATCA_MAX_RETRIES` | `2` | Extra attempts on network errors and 5xx (4xx is never retried) |
| `ZATCA_RETRY_BACKOFF` | `1` | Seconds before the first retry, doubled each time |
| `ZATCA_SANDBOX_OTP` | `123345` | OTP the management command uses for sandbox organizations |

The organization's `environment` field (`sandbox` / `simulation` / `production`) picks the base URL
and the certificate template.

### Management command

```bash
python manage.py zatca_onboard <egs_unit_id>              # sandbox: uses ZATCA_SANDBOX_OTP
python manage.py zatca_onboard <egs_unit_id> --otp 482913 # simulation / production
#   --force     regenerate the CSR even if a production CSID exists
#   --skip-csr  reuse the CSR already stored
```

It runs `generate_csr` and then `obtain_compliance_csid`, and prints the status, requestID,
certificate serial/issuer/expiry and ZATCA's response with secrets redacted.

### Secrets

Private keys, CSID tokens and secrets are stored with `EncryptedTextField`, never returned by the
API or shown in the admin, and never logged. `OnboardingLog` stores a summary of each request
(URL, headers with `OTP`/`Authorization` redacted, body sizes) and ZATCA's response with
`binarySecurityToken` and `secret` replaced by `[REDACTED]`.

### Live sandbox test

```bash
pytest -m zatca_live -s
```

Runs real onboarding against the developer-portal sandbox: CSR -> compliance CSID -> compliance checks ->
production CSID -> signing of a simplified and a standard invoice, plus negative controls (tampered documents must be
rejected). Skipped by default; needs outbound HTTPS to `gw-fatoora.zatca.gov.sa`.

### Compliance checks and Production CSID (steps 3 and 4)

`POST /api/v1/egs-units/{id}/compliance-checks/` (owner/admin) builds one sample document for every type
the unit issues (standard and/or simplified, each as invoice, credit note and debit note: 3 or 6
documents), signs them with the **Compliance** certificate and sends each to `POST /compliance/invoices`.

- The samples live in memory and use a **throwaway ICV/PIH chain** (1, 2, 3 ... starting at the initial
  PIH). The unit's real `icv_counter` / `last_invoice_hash` are never touched and no `Invoice` rows are created.
- All documents are always sent, so one run lists every problem. **Warnings pass** and are returned and stored;
  any error fails the step (`400 compliance_checks_failed` with `results`, ZATCA's messages per document).
- Every result is written to `OnboardingLog` (step `compliance_check`). Success sets status `compliance_checked`.
  The step can be repeated.

`POST /api/v1/egs-units/{id}/production-csid/` (owner/admin) needs status `compliance_checked`, calls
`POST /production/csids` with the compliance credentials, stores the production token/secret (encrypted) and
certificate, sets status `production_csid` and `onboarded_at`. From then on **real invoices are signed with
the production certificate**.

```bash
python manage.py zatca_onboard <egs_unit_id> --full     # CSR, compliance CSID, checks, production CSID
```

## Signing invoices

`POST /api/v1/invoices/{uuid}/sign/` (or any `POST /api/v1/invoices/`, which signs by default) calls
`einvoicing.services.signing.sign_and_store`, which does this in **one transaction**:

```
lock invoice -> reserve_icv() (locks the EGS unit) -> set icv + pih -> build UBL XML -> hash -> ECDSA signature
-> XAdES block -> QR -> save xml_unsigned / xml_signed / invoice_hash / qr_code, status "signed" -> advance_chain(hash)
```

- Any failure rolls the transaction back, so the ICV and the PIH are **not consumed**.
- An invoice that already has signed XML is **never signed again** (the call returns it unchanged). Its ICV, PIH
  and hash are part of the chain, so retries resend the *same* signed XML.
- The unit must be onboarded (status `production_csid`), otherwise `409 egs_unit_not_onboarded`.
- **Submission is the default.** `POST /invoices/` signs and queues the invoice for ZATCA unless you pass `"auto_submit": false`;
  `POST /sign/` queues it unless you pass `{"submit": false}`. Opting out is stored as `submit_disabled` on the invoice (neither the queue
  nor crash recovery will send it until someone calls `POST /submit/`, which lifts the flag). `auto_submit: false` alone only validates
  and stores; add `"auto_sign": true` to also sign without sending.
- Signing never fails the creation: if it fails (e.g. the unit is not onboarded yet), the invoice is saved as `validated` and the response
  has a `signing_error` (bilingual). Re-posting the same `external_id` signs and queues it once the problem is fixed.
- Only SAR invoices can be turned into ZATCA XML (`422 xml_build_failed` otherwise).

Code map: `zatca/xml_builder.py` (UBL), `zatca/signing.py` (hash, XAdES, QR; the module docstring lists every
ZATCA quirk), `zatca/samples.py` (compliance sample documents), `services/signing.py` (transaction).

### Local validation with ZATCA's SDK

ZATCA's SDK is a Java tool; it is not redistributed here (`zatca-sdk/` is git-ignored).

1. Install a JDK **11 to 14** (newer versions are not supported by the SDK), e.g. Windows:
   `winget install EclipseAdoptium.Temurin.11.JDK`; check with `java -version`. (If Java is not on the PATH, the
   code also looks in `JAVA_HOME` and the usual Windows/Linux JDK folders.)
2. Download the SDK zip from the *E-Invoicing > Compliance Enablement Toolbox > Download SDK* page at zatca.gov.sa
   (https://zatca.gov.sa/en/E-Invoicing/SystemsDevelopers/ComplianceEnablementToolbox/Pages/DownloadSDK.aspx),
   unzip it and point `ZATCA_SDK_PATH` (in `.env`) at the folder that contains `Apps/`, `Configuration/` and `Data/`
   (default: `./zatca-sdk`).
3. **Windows only:** the zip ships the launchers with neutral extensions. Copy `Apps/fatoora.ba_` to
   `Apps/fatoora.bat` and `Apps/jq.ex_` to `Apps/jq.exe`. You do **not** need to run `install.bat`: it only sets
   `SDK_CONFIG` / `FATOORA_HOME` / `PATH` permanently and rewrites `Configuration/config.json`, and we set the same
   things per process (with a throw-away config holding absolute paths), so nothing outside the project changes.
   On Linux/macOS: `chmod +x Apps/fatoora` and install `jq`.
4. Validate any signed invoice:

   ```bash
   python manage.py zatca_validate <invoice_uuid>
   ```

   It prints our own self-check (hash, signature, digests), writes the XML to a temp file and runs
   `fatoora -validate -invoice <file>` (with the invoice's own PIH, because the SDK otherwise compares it with the
   single value in `Data/PIH/pih.txt`).

`einvoicing/zatca/sdk.py` wraps the CLI. Sample XMLs are discovered recursively in `Data/Samples` (newer SDKs ship
signed samples there) **and** `Data/Input` (SDK 3.0.x has none), so either layout works.
`pytest tests/test_zatca_xml.py` checks `compute_invoice_hash()` against the hash ZATCA put inside each signed
sample (skipped when the SDK has no samples), and `pytest tests/test_sdk_validation.py -s` signs a simplified invoice,
a standard invoice and a credit note and runs `fatoora -generateHash`, `-sign`, `-qr` and `-validate` on them
(skipped without SDK/Java; `-s` shows the full SDK output).

**What the SDK 3.0.8 results mean.** Our documents pass its XSD, EN 16931 and ZATCA business rules, its signature
and PIH checks, and `fatoora -generateHash` returns exactly our `compute_invoice_hash()`. Its *QR* validator is
older than the live ZATCA server and disagrees with it on simplified invoices: it wants a trailing `Z` in tag 3 and
public key / R / S in tags 7-9, while the live server rejects that layout (`publicKey_QRCODE_INVALID`, ...). We follow
the live server (and the current spec), so `fatoora -validate` reports the QR stage as failed for simplified
invoices (codes `timeStamp`, `R`, `S`, `vatTotal`) and then skips its SIGNATURE and PIH stages. The tests also
re-validate with the SDK's own QR layout swapped in, and the whole validation passes.

**Address fields.** The SDK's rules (and the national address format) want a 4-digit *additional number*
(`PlotIdentification`, BR-KSA-09/63) and a region (`CountrySubentity`, BR-KSA-10) in the seller and buyer
addresses. The live sandbox does not insist on them, so they are optional: set `additional_number` and `province`
on the organization (`/api/v1/organization/`) and send `additional_number` / `province` in the standard invoice's
`buyer`; they are emitted whenever present.

### Sandbox note

The developer-portal sandbox issues a **production certificate that is not bound to your CSR key** (observed live;
the compliance certificate is). Invoices signed there carry a signature that does not verify against the embedded
production certificate. This only affects the sandbox; simulation/production certificates match the key.

## Invoice lifecycle

```
                       POST /invoices/                      POST /invoices/ (default) or POST /sign/
  (client) ───────────────────────────► validated ──────────────────────────────────────────► signed
                                                                                                  │  submit requested
                                                                                                  ▼  (the default; opt out with submit=false)
        ┌──────────── 5xx / timeout / network, attempts left ───────────────────────────────  submitting  ◄──┐
        │                                                                                         │          │ /retry/ (owner/admin)
        │ retry later, SAME payload                                              ZATCA answers    │          │
        └─────────────────────────────────────────────────────────────►          ┌────────────────┼──────────┴───────────┐
                                                                                 ▼                ▼                      ▼
                                                                  200/202/409/dup: cleared   400: rejected      retries exhausted or
                                                                  (standard) or reported     (final, errors     unexpected answer: error
                                                                  (simplified)               stored)
```

| Status | Meaning |
|---|---|
| `validated` | Stored and checked; not signed. |
| `signed` | XML, hash, QR and ICV/PIH are fixed for good. Waiting for a submit request or its turn in the queue. |
| `submitting` | At least one attempt was made and its outcome at ZATCA is unknown (timeout, dropped connection, 5xx), or a retry is scheduled (`next_retry_at`). |
| `cleared` / `reported` | ZATCA accepted it (200, 202 with warnings, or "already received"). `cleared_xml` / `cleared_qr_code` are stored for standard invoices. |
| `rejected` | ZATCA answered 400. Final: the content is wrong, `zatca_errors` lists why (bilingual). Issue a corrected document; it cannot be retried. |
| `error` | Retries ran out (or ZATCA answered something unexpected). The signed invoice is untouched; an owner/admin can `POST /retry/`. |

Standard (B2B) invoices go to **clearance** (`POST /invoices/clearance/single`, `Clearance-Status: 1`), simplified (B2C)
invoices to **reporting** (`POST /invoices/reporting/single`, `Clearance-Status: 0`), both with the *production* CSID.
The buyer of a standard invoice must receive `GET /invoices/{uuid}/cleared-xml/` (ZATCA's stamped XML, with ZATCA's own QR in
`cleared_qr_code`), not our signed XML. Simplified invoices have no cleared XML: the signed XML is final.

### Retry rules (read this before touching the code)

1. **An invoice is signed once.** Every attempt resends the exact stored `xml_signed` + `invoice_hash` + `uuid`. Nothing is
   rebuilt, re-signed or renumbered on retry, so the ICV/PIH chain is never affected.
2. **A timeout is not a failure.** If the request times out or the connection drops, ZATCA may have processed it. The
   invoice stays `submitting` and the same payload is sent again. "Already received" counts as success.
3. **Only network errors, timeouts and 5xx are retried**, with exponential backoff and +/-20 % jitter: after the 1st
   failed attempt 1 min, then 5 min, 15 min, 1 h, 3 h, 6 h (repeating), up to `ZATCA_SUBMIT_MAX_ATTEMPTS` (7) attempts, then
   `error`. **400 is never retried** (`rejected`). 429 waits (`Retry-After`, at least 60 s) without using an attempt.
4. **401/403 do not burn retries.** ZATCA refused our credentials, so it did not process the request: the EGS unit's queue is
   paused (`credentials_need_attention`, `queue_paused_at`, `queue_pause_reason` on `/egs-units/`), the invoice keeps its status
   and attempt count, and nothing is sent for that unit until the credentials are fixed. A new production CSID resumes the queue
   automatically; `POST /egs-units/{id}/resume-queue/` does it manually.
5. **303** means clearance is switched off for the taxpayer: the same signed payload is reported instead (same attempt).
6. **One worker per invoice.** A short row lock plus a lease (`lease_until`, `ZATCA_SUBMIT_LEASE_SECONDS`) guarantee that two
   workers never submit the same invoice at once. If a worker dies mid-flight the lease expires and the payload is resent.
7. Every attempt is a `Submission` row (outcome, HTTP status, ZATCA warnings/errors, duration). Credentials are never stored.

**What the sandbox really does** (measured, `pytest -m zatca_live -s`): a second submission of the same invoice answers
**200 again** (`REPORTED` / `CLEARED`), not 409, and a repeated clearance returns `clearedInvoice` again, **re-stamped**
(different SigningTime and signature). The first stored cleared XML is therefore never overwritten, and a repeat only fills it
in when the first answer was lost. Production may answer 409 for duplicates; both are handled. The sandbox also accepted a
`uuid` that did not match the XML, and it accepts a standard invoice on the reporting endpoint, but rejects a simplified one on
the clearance endpoint (`XML-INVOICE-ERROR`). 303 and 409 could not be provoked in the sandbox; they are covered by mocked tests.

### The queue

- `sign_and_store(invoice)` (submit is the default) sets `submit_requested_at` and queues the Celery task
  `einvoicing.tasks.submit_invoice` on queue `zatca` with `transaction.on_commit`, so a rolled-back signature queues nothing.
  `sign_and_store(invoice, submit=False)` (`auto_submit: false`, `/sign/` with `{"submit": false}`) stores `submit_disabled=true` instead.
- Beat jobs: every 5 min *recovery* (re-queues `signed` and stuck `submitting` invoices that nobody queued, e.g. after a crash or
  broker outage: only invoices **signed more than 10 minutes ago** (`ZATCA_RECOVERY_MIN_AGE_SECONDS`) with `submit_disabled` false, so
  signed-but-never-submitted invoices are picked up too); every 30 min *deadline alert* (simplified invoices signed more than
  `ZATCA_DEADLINE_ALERT_HOURS` = 20 h ago and still not reported, **whether or not a submission was ever requested or the client opted out**:
  log warning + webhook `invoice.reporting_deadline_approaching`, once per invoice; ZATCA's limit is 24 h); daily *certificate expiry*
  warning (within `ZATCA_CERT_EXPIRY_WARNING_DAYS` = 30).
- `ZATCA_ORG_RATE_LIMIT_PER_MINUTE` (60) caps ZATCA calls per organization per minute (Redis cache, fixed window); excess work
  is delayed, never dropped, so one tenant cannot flood the queue.

### Running the worker and beat (Windows)

Redis and PostgreSQL must be up (`docker compose up -d`). Use two terminals, both with the virtualenv active:

```bash
celery -A config worker -P solo -l info -Q zatca,default     # terminal 1: the worker (solo pool: Celery's prefork does not work on Windows)
celery -A config beat -l info                                 # terminal 2: the scheduler for the periodic jobs
```

On Linux the default pool works: `celery -A config worker -l info -Q zatca,default -c 4`. Without `-Q zatca,default` the
`zatca` queue is never consumed. With `-P solo` one task runs at a time; start several workers for more throughput.

| Variable | Default | Meaning |
|---|---|---|
| `ZATCA_SUBMIT_MAX_ATTEMPTS` | `7` | Attempts per invoice, including the first |
| `ZATCA_SUBMIT_BACKOFF` | `60,300,900,3600,10800,21600` | Seconds to wait after the 1st, 2nd, ... failure (last value repeats) |
| `ZATCA_SUBMIT_JITTER` | `0.2` | +/- fraction of random jitter on each delay |
| `ZATCA_SUBMIT_LEASE_SECONDS` | `120` | How long a worker owns an invoice (must exceed `ZATCA_TIMEOUT`) |
| `ZATCA_ORG_RATE_LIMIT_PER_MINUTE` | `60` | ZATCA calls per organization per minute (`0` = off) |
| `ZATCA_RECOVERY_GRACE_SECONDS` / `ZATCA_RECOVERY_BATCH` | `600` / `200` | Recovery job: skip invoices queued within the grace period; max per run |
| `ZATCA_RECOVERY_MIN_AGE_SECONDS` | `600` | Recovery only touches invoices signed longer ago than this |
| `ZATCA_DEADLINE_ALERT_HOURS` | `20` | Reporting deadline alert threshold |
| `ZATCA_CERT_EXPIRY_WARNING_DAYS` | `30` | Certificate expiry warning window |
| `WEBHOOK_TIMEOUT` / `WEBHOOK_MAX_ATTEMPTS` / `WEBHOOK_BACKOFF` | `10` / `6` / `30,120,600,3600,21600` | Webhook delivery |
| `WEBHOOK_ALLOW_PRIVATE_URLS` | `false` | Allow http / private-address webhook URLs (development only) |
| `CACHE_URL` | `REDIS_URL` | Redis used for the rate limiter |

### Submitting from the API

```bash
# validate, sign and queue in one call (the default; a failed signature keeps the invoice `validated` and adds `signing_error`)
curl -X POST $HOST/api/v1/invoices/ -H "Authorization: Api-Key $KEY" -H 'Content-Type: application/json' \
     -d '{"external_id": "POS-1001", ...}'
# opt out: store only ("auto_submit": false), or sign without sending ("auto_submit": false, "auto_sign": true / POST /sign/ {"submit": false})
curl -X POST $HOST/api/v1/invoices/$UUID/submit/ -H "Authorization: Api-Key $KEY"    # 202 {"status": "signed", ...}
curl $HOST/api/v1/invoices/$UUID/ -H "Authorization: Api-Key $KEY"                   # status, zatca_status, zatca_warnings, ...
```

`GET /invoices/{uuid}/` shows `status`, `zatca_status` (`PASS` / `WARNING` / `ERROR`), `zatca_warnings` and `zatca_errors`
(each `{code, category, message_en, message_ar}`: ZATCA's text plus Arabic for the codes we know and a generic pointer otherwise),
`cleared_qr_code`, `attempts`, `next_retry_at`, `last_error`, `submissions` and `links` (`self`, `xml`, `cleared_xml`).

## Webhooks

Create an endpoint (`POST /api/v1/webhooks/`, JWT owner/admin) with `{"url": "https://...", "events": [...]}`; an empty `events`
list means every event. The response contains the HMAC `secret` **once**. Events: `invoice.signed`, `invoice.cleared`,
`invoice.reported`, `invoice.rejected`, `invoice.error`, `invoice.reporting_deadline_approaching`, `usage.threshold` (fired once at 80 % and once at 100 % of the month's invoice quota; `data` holds `threshold`, `used`, `quota`, `period`, `plan`) (plus `webhook.test` from `/test/`).

```http
POST /your/hook HTTP/1.1
Content-Type: application/json
X-Fatoora-Event: invoice.cleared
X-Fatoora-Delivery: 8123
X-Fatoora-Signature: sha256=9f2c...e1   (hex HMAC-SHA256 of the raw request body with your endpoint secret)

{"created_at":"2026-11-03T10:15:00.123456+00:00","data":{"invoice":{"accepted_as_duplicate":false,"cleared_qr_code":"AQxB...",
"cleared_xml_url":"/api/v1/invoices/3f1c.../cleared-xml/","document_type":"invoice","external_id":"ERP-1001","icv":42,
"invoice_hash":"8Dx...=","invoice_number":"INV-1001","invoice_type":"standard","last_error":null,"qr_code":"AQxB...",
"signed_at":"2026-11-03T10:14:58+00:00","status":"cleared","submitted_at":"2026-11-03T10:15:00+00:00",
"uuid":"3f1c...","xml_url":"/api/v1/invoices/3f1c.../xml/","zatca_errors":[],"zatca_status":"PASS","zatca_warnings":[]}},"event":"invoice.cleared"}
```

Keys are sorted and there is no whitespace, so you can also hash the body you received byte for byte. **Verify the signature
over the raw body before parsing it**, compare in constant time, and answer 2xx quickly (anything else is retried after 30 s,
2 min, 10 min, 1 h, 6 h; 6 attempts). Deliveries may repeat: deduplicate on `X-Fatoora-Delivery`. A failing webhook never
changes an invoice.

PHP (Laravel):

```php
public function handle(Request $request)
{
    $expected = 'sha256=' . hash_hmac('sha256', $request->getContent(), config('services.fatoora.webhook_secret'));
    if (! hash_equals($expected, (string) $request->header('X-Fatoora-Signature'))) {
        abort(401, 'Invalid signature');
    }
    $event = $request->header('X-Fatoora-Event');          // e.g. invoice.cleared
    $invoice = $request->json('data.invoice');
    // ... update your order; respond fast
    return response()->noContent();
}
```

Python (Flask / Django):

```python
import hashlib, hmac

def verify(secret: str, raw_body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")

# Django view:  if not verify(SECRET, request.body, request.headers.get("X-Fatoora-Signature")): return HttpResponse(status=401)
```

Webhook URLs must be `https` and must not resolve to private, loopback or link-local addresses (SSRF protection; relaxed by
`WEBHOOK_ALLOW_PRIVATE_URLS` for local development) - checked when the endpoint is saved and again at every delivery.

## Dashboard (frontend/)

A single-page app for the customers of Fatoora Connect: Vite + React + TypeScript, Tailwind CSS v4 (logical `ms-`/`me-`/`ps-`/`pe-`/
`start-`/`end-` utilities everywhere, so RTL is the default and English flips the layout), react-router, TanStack Query, axios,
react-i18next and IBM Plex Sans Arabic (self-hosted with `@fontsource`).

```bash
cd frontend
cp .env.example .env        # VITE_API_BASE_URL=http://127.0.0.1:8000
npm install
npm run dev                 # http://localhost:5173
npm test                    # Vitest + React Testing Library
npm run lint                # ESLint (typescript-eslint, react-hooks) - must stay at 0 errors
npm run build               # type-check (tsc) + production build into frontend/dist
```

Run both servers (two terminals, with Postgres and Redis up via `docker compose up -d`):

```bash
python manage.py runserver                 # API on http://127.0.0.1:8000
cd frontend && npm run dev                 # dashboard on http://localhost:5173
# for invoices to actually reach ZATCA also run the worker + beat (see "Running the worker and beat")
```

| Variable | Where | Meaning |
|---|---|---|
| `VITE_API_BASE_URL` | `frontend/.env` | Backend origin, no trailing slash and no `/api/v1` (default `http://127.0.0.1:8000`). Also pre-fills the base URL on the developer docs page. |
| `CORS_ALLOWED_ORIGINS` | backend `.env` | Comma-separated browser origins allowed to call the API (default `http://localhost:5173,http://127.0.0.1:5173`). Add your production dashboard origin here. `X-Organization-ID` is an allowed header. |

**Screens:** login / register (organization + national address, validated with the backend's rules: VAT 15 digits starting and ending
with 3, CRN 10, building 4, additional number 4, postal code 5) · onboarding wizard (create unit, CSR, OTP, compliance CSID,
6 compliance checks with live pass/fail, production CSID, done; it resumes at the right step from `onboarding_status`) · home
(counts by status, rejected / error lists, reporting-deadline alert, certificate expiry, paused queues with a resume button) ·
invoices (filters, search, pagination, detail with status timeline, lines, ZATCA warnings and errors in Arabic, QR image, signed and
cleared XML download, retry) · EGS units · API keys and webhook secrets (shown **once**, behind an explicit "I saved it"
confirmation) · webhooks with delivery log · developer docs (curl, PHP/Laravel, C#, Python, webhook verification in PHP and Python,
filled with your own base URL) · settings.

**How it works**

- `src/api/client.ts`: axios with the JWT access token, `X-Organization-ID` and `Accept-Language` on every request. A 401 triggers
  **one** shared token refresh (any number of simultaneous 401s wait for the same refresh) and a single retry of each request; if the
  refresh token is refused the session ends and the user lands on the login page.
- Roles: `GET /auth/me/` returns the role per organization; owners and admins see write buttons, viewers do not (and the backend
  refuses their writes anyway). Users in several organizations get a switcher in the header.
- The environment badge (sandbox / simulation / production) is always visible in the header.
- i18n: Arabic is the default, English is one click away; the choice is stored in the browser and `<html lang dir>` follows it. Every
  string lives in `src/i18n/locales/{ar,en}/<section>.json` (a test fails if the two languages differ, if a `t('...')` key is missing,
  or if a page contains hard-coded text). Backend errors arrive bilingual (`message_en` / `message_ar`) and are shown in the current language.
  Amounts are formatted as SAR with Western digits (`SAR 46.00` / `46.00 ر.س.`), dates in the Riyadh time zone.
- Status colours are defined once (`components/ui/status-styles.ts`): reported / cleared green, submitting blue, rejected red, error orange.
- The types in `src/api/types.ts` are hand-written from `/api/schema/`; keep them in sync when a serializer changes.

## ZATCA notes for invoice signing

- `EGSUnit.icv_counter` must only change through `einvoicing.services.reserve_icv()`, which locks the
  row with `SELECT … FOR UPDATE`. Call it inside the same `transaction.atomic()` block that signs the
  invoice, then call `advance_chain()` with the new invoice hash.
- `EGSUnit.last_invoice_hash` starts at ZATCA's initial PIH:
  `NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ==`
  (base64 of the hex SHA-256 digest of `"0"`, as used by ZATCA's SDK).
- EGS serial numbers are generated as `1-<EGS_SOLUTION_NAME>|2-<EGS_MODEL_NAME>|3-<uuid4>`.

## Plans and usage limits

No payment gateway: plans are activated by hand in the Django admin (Billing -> Subscriptions -> pick the plan, then the
action *Activate for 1 month / 1 year*). Plans live in the `Plan` table (seeded by migration `billing/0002`; edit them in the admin).

| Plan | Price / month | Signed invoices / month | EGS units | Environments |
|---|---|---|---|---|
| Sandbox (free, default for every new organization) | 0 | 200 | 2 | sandbox, simulation |
| Starter | 99 SAR | 500 | 1 | + production |
| Business | 249 SAR | 3,000 | 3 | + production |
| Pro | 599 SAR | 15,000 | 10 | + production |

- Usage = invoices **signed** per calendar month (Asia/Riyadh), counted by a row-locked counter inside the signing transaction
  (a failed signing counts nothing). Over the quota, signing answers **402 `quota_exceeded`** (bilingual).
- **Submission is never blocked.** An invoice that is already signed is always sent to ZATCA, over quota, expired or cancelled
  (a legal obligation); `einvoicing/services/submission.py` does not import billing (there is a test for it).
- The `production` environment needs an active paid subscription (402 `subscription_inactive` when signing, 400 when switching).
- Creating EGS units, active API keys and webhooks is limited by the plan (402 `plan_limit_*`).
- `GET /api/v1/billing/` returns the plan, usage, limits, period end and the plans to compare (dashboard page *الباقة والاستخدام*;
  the Upgrade button opens WhatsApp with a prefilled Arabic message; number = `SALES_WHATSAPP_NUMBER`).

## Production deployment

Everything for a single Ubuntu server (nginx + gunicorn + systemd, PostgreSQL 16 and Redis on the same machine, no Docker) is in
`deploy/`; the step-by-step guide is **[DEPLOY.md](DEPLOY.md)**. Production settings (`config.settings.prod`) read everything from
the environment (`deploy/env.production.example` lists every variable); `python manage.py check --deploy` passes with it.
`GET /api/health/` (no auth, no secrets) reports database and Redis; login / refresh / register are rate limited per IP.

## Project layout

```
frontend/        the React dashboard (see "Dashboard")
config/          settings (base/dev/prod/test), urls, celery, wsgi/asgi
core/            EncryptedTextField, bilingual errors + exception handler, validators, admin base
accounts/        custom User (email login), register endpoint
tenants/         Organization, Membership, OrganizationScopedMixin, OrganizationPermission
einvoicing/      EGSUnit, Invoice, InvoiceLine, Submission, OnboardingLog, calculations, API
  services/      invoice logic (__init__.py), ZATCA onboarding (onboarding.py), signing + chain (signing.py)
  zatca/         environments, crypto (keys, CSR, certificates), httpx client, redaction,
                 xml_builder (UBL 2.1), signing (hash, XAdES, QR), samples (compliance documents)
  services/      ... + submission.py (clearance/reporting attempts), webhooks.py, maintenance.py (beat jobs)
  tasks.py       Celery tasks (submit_invoice on queue `zatca`, deliver_webhook, beat jobs)
  management/    `zatca_onboard` (--full) and `zatca_validate` commands
api_keys/        APIKey model, Api-Key authentication, key management API
billing/         Plan, Subscription, UsageCounter, quota + limits enforcement, GET /billing/
deploy/          systemd units, nginx template, env.production.example, setup/deploy/backup/https scripts
tests/           pytest suite
```
