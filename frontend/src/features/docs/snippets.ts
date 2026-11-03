// Code samples shown on the developer docs page. Pure functions so they can be tested.

export interface SampleInvoice {
  external_id: string
  invoice_number: string
  invoice_type: 'simplified'
  document_type: 'invoice'
  issue_date: string
  issue_time: string
  currency: 'SAR'
  lines: { name: string; quantity: string; unit_price: string; tax_category: 'S' }[]
  line_extension_amount: string
  tax_exclusive_amount: string
  tax_amount: string
  tax_inclusive_amount: string
  payable_amount: string
}

export function sampleInvoice(today: string): SampleInvoice {
  return {
    external_id: 'POS-1001',
    invoice_number: 'INV-1001',
    invoice_type: 'simplified',
    document_type: 'invoice',
    issue_date: today,
    issue_time: '14:30:00',
    currency: 'SAR',
    lines: [
      { name: 'Coffee', quantity: '2', unit_price: '10.00', tax_category: 'S' },
      { name: 'Cake', quantity: '1', unit_price: '20.00', tax_category: 'S' },
    ],
    line_extension_amount: '40.00',
    tax_exclusive_amount: '40.00',
    tax_amount: '6.00',
    tax_inclusive_amount: '46.00',
    payable_amount: '46.00',
  }
}

const trim = (url: string) => url.replace(/\/+$/, '')

/** A PHP array literal (short syntax) for a JSON-like value. */
export function toPhp(value: unknown, depth = 0): string {
  const pad = '    '.repeat(depth + 1)
  const end = '    '.repeat(depth)
  if (Array.isArray(value)) return `[\n${value.map((v) => `${pad}${toPhp(v, depth + 1)},`).join('\n')}\n${end}]`
  if (value && typeof value === 'object') {
    return `[\n${Object.entries(value).map(([k, v]) => `${pad}'${k}' => ${toPhp(v, depth + 1)},`).join('\n')}\n${end}]`
  }
  if (typeof value === 'string') return `'${value.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`
  return String(value)
}

export function curlSample(baseUrl: string, apiKey: string, invoice: SampleInvoice): string {
  return `curl -X POST "${trim(baseUrl)}/api/v1/invoices/" \\
  -H "Authorization: Api-Key ${apiKey}" \\
  -H "Content-Type: application/json" \\
  -d '${JSON.stringify(invoice, null, 2)}'`
}

export function phpSample(baseUrl: string, apiKey: string, invoice: SampleInvoice): string {
  return `<?php

use Illuminate\\Support\\Facades\\Http;

$response = Http::withHeaders(['Authorization' => 'Api-Key ${apiKey}'])
    ->acceptJson()
    ->post('${trim(baseUrl)}/api/v1/invoices/', ${toPhp(invoice)});

if ($response->failed()) {
    // The error body is bilingual: code, message_en, message_ar and per-field errors.
    report($response->json());
}

$invoice = $response->json();   // $invoice['status'] is "signed" right away, then "reported" / "cleared"
`
}

export function csharpSample(baseUrl: string, apiKey: string, invoice: SampleInvoice): string {
  return `using System.Net.Http;
using System.Text;

using var client = new HttpClient { BaseAddress = new Uri("${trim(baseUrl)}") };
client.DefaultRequestHeaders.Add("Authorization", "Api-Key ${apiKey}");

var json = """
${JSON.stringify(invoice, null, 2)}
""";

var response = await client.PostAsync(
    "/api/v1/invoices/",
    new StringContent(json, Encoding.UTF8, "application/json"));

Console.WriteLine((int)response.StatusCode);          // 201 created, 200 if external_id already exists
Console.WriteLine(await response.Content.ReadAsStringAsync());
`
}

export function pythonSample(baseUrl: string, apiKey: string, invoice: SampleInvoice): string {
  return `import requests

response = requests.post(
    "${trim(baseUrl)}/api/v1/invoices/",
    headers={"Authorization": "Api-Key ${apiKey}"},
    json=${JSON.stringify(invoice, null, 4).replace(/\n/g, '\n    ')},
    timeout=30,
)
response.raise_for_status()
invoice = response.json()
print(invoice["status"], invoice["uuid"])
`
}

export function statusSample(baseUrl: string, apiKey: string): string {
  return `curl "${trim(baseUrl)}/api/v1/invoices/<uuid>/" -H "Authorization: Api-Key ${apiKey}"`
}

export const webhookPhp = `<?php
// routes/api.php: Route::post('/fatoora/webhook', [FatooraWebhookController::class, 'handle']);

public function handle(Request $request)
{
    $expected = 'sha256=' . hash_hmac('sha256', $request->getContent(), config('services.fatoora.webhook_secret'));

    if (! hash_equals($expected, (string) $request->header('X-Fatoora-Signature'))) {
        abort(401, 'Invalid signature');
    }

    $event   = $request->header('X-Fatoora-Event');     // e.g. invoice.cleared
    $invoice = $request->json('data.invoice');          // uuid, status, cleared_qr_code, zatca_errors, ...

    // update your order, then answer fast
    return response()->noContent();
}
`

export const webhookPython = `import hashlib
import hmac

def verify(secret: str, raw_body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")

# Django view
def fatoora_webhook(request):
    if not verify(WEBHOOK_SECRET, request.body, request.headers.get("X-Fatoora-Signature")):
        return HttpResponse(status=401)
    event = request.headers["X-Fatoora-Event"]        # e.g. invoice.reported
    payload = json.loads(request.body)["data"]["invoice"]
    # ... update your order
    return HttpResponse(status=204)
`
