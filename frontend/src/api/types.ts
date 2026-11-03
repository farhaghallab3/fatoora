// Hand-written from /api/schema/ (drf-spectacular). Keep in sync with the backend serializers.
import type { BilingualError } from '../lib/errors'

export interface Page<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export type Role = 'owner' | 'admin' | 'viewer'
export type Environment = 'sandbox' | 'simulation' | 'production'
export type InvoiceStatus =
  | 'draft'
  | 'validated'
  | 'signed'
  | 'submitting'
  | 'submitted'
  | 'cleared'
  | 'reported'
  | 'rejected'
  | 'error'
export type InvoiceType = 'standard' | 'simplified'
export type DocumentType = 'invoice' | 'credit_note' | 'debit_note'
export type OnboardingStatus =
  | 'not_started'
  | 'csr_generated'
  | 'compliance_csid'
  | 'compliance_checked'
  | 'production_csid'
  | 'failed'
export type InvoiceTypes = 'both' | 'standard_only' | 'simplified_only'

export interface User {
  id: number
  email: string
  first_name: string
  last_name: string
}
export interface MeOrganization {
  id: number
  name: string
  name_ar: string
  vat_number: string
  environment: Environment
  role: Role
  can_write: boolean
}
export interface Me {
  user: User
  organizations: MeOrganization[]
  current_organization_id: number | null
}
export interface TokenPair {
  access: string
  refresh: string
}

export interface Organization {
  id: number
  name: string
  name_ar: string
  vat_number: string
  commercial_registration_number: string
  street: string
  building_number: string
  additional_number: string
  city: string
  district: string
  province: string
  postal_code: string
  country_code: string
  short_address: string
  industry: string
  environment: Environment
}
export type OrganizationInput = Omit<Organization, 'id' | 'country_code'> & { country_code?: string }
export interface RegisterInput {
  email: string
  password: string
  first_name?: string
  last_name?: string
  organization: OrganizationInput
}

export interface DashboardBrief {
  uuid: string
  invoice_number: string
  external_id: string
  invoice_type: InvoiceType
  status: InvoiceStatus
  payable_amount: string
  updated_at: string
  signed_at: string | null
  error: (BilingualError & { category: string }) | null
  last_error: BilingualError | null
  hours_since_signed?: number
}
export type StatusCounts = Record<InvoiceStatus | 'total', number>
export interface DashboardStats {
  generated_at: string
  counts: { today: StatusCounts; last_7_days: StatusCounts; last_30_days: StatusCounts }
  needs_attention: { rejected_count: number; error_count: number; rejected: DashboardBrief[]; error: DashboardBrief[] }
  reporting_deadline: { threshold_hours: number; limit_hours: number; count: number; invoices: DashboardBrief[] }
  certificates: { egs_unit_id: number; name: string; expires_at: string; days_left: number; state: 'expiring' | 'expired' }[]
  paused_queues: { egs_unit_id: number; name: string; reason: string; paused_at: string; credentials_need_attention: boolean }[]
  egs_units: { total: number; onboarded: number }
}

export interface ZatcaBlock {
  status_code?: number | null
  code?: string
  message?: string
}
export type OnboardingError = BilingualError & { zatca?: ZatcaBlock }
export interface EGSUnit {
  id: number
  name: string
  common_name: string
  vat_group_member_tin: string
  serial_number: string
  invoice_types: InvoiceTypes
  onboarding_status: OnboardingStatus
  onboarding_error: OnboardingError | null
  onboarded_at: string | null
  certificate_expires_at: string | null
  icv_counter: number
  has_private_key: boolean
  has_compliance_csid: boolean
  has_production_csid: boolean
  credentials_need_attention: boolean
  queue_paused_at: string | null
  queue_pause_reason: string
  is_active: boolean
  created_at: string
}
export interface OnboardingLog {
  id: number
  step: string
  success: boolean
  response_status_code: number | null
  created_at: string
}
export interface OnboardingInfo {
  status: OnboardingStatus
  has_csr: boolean
  has_compliance_csid: boolean
  has_production_csid: boolean
  certificate_expires_at: string | null
  onboarded_at: string | null
  last_error: OnboardingError | null
  logs: OnboardingLog[]
}
export interface ZatcaMessage {
  code: string
  category: string
  message_en: string
  message_ar: string
  hint_en?: string
  hint_ar?: string
}
export interface ComplianceResult {
  document: string
  uuid: string
  passed: boolean
  status: string
  http_status: number | null
  warnings: Array<Partial<ZatcaMessage> & { message?: string }>
  errors: Array<Partial<ZatcaMessage> & { message?: string }>
}
export interface ComplianceResponse {
  status: OnboardingStatus
  passed: boolean
  results: ComplianceResult[]
}

export interface InvoiceLine {
  line_number: number
  name: string
  quantity: string
  unit_price: string
  discount: string
  tax_category: string
  tax_percent: string
  line_extension_amount: string
  tax_amount: string
  rounding_amount: string
}
export interface Submission {
  attempt_number: number
  endpoint: string
  outcome: string
  response_status_code: number | null
  validation_status: string
  error_message: string
  duration_ms: number | null
  created_at: string
}
export interface InvoiceListItem {
  uuid: string
  external_id: string
  invoice_number: string
  invoice_type: InvoiceType
  document_type: DocumentType
  issue_date: string
  issue_time: string
  currency: string
  payable_amount: string
  tax_amount: string
  status: InvoiceStatus
  is_demo?: boolean
  created_at: string
  updated_at: string
}
export interface InvoiceDetail extends InvoiceListItem {
  buyer: { name: string | null; vat_number: string | null; city: string | null; street: string | null } | null
  line_extension_amount: string
  allowance_total: string
  tax_exclusive_amount: string
  tax_inclusive_amount: string
  icv: number | null
  invoice_hash: string
  qr_code: string
  cleared_qr_code: string
  signed_at: string | null
  submit_requested_at: string | null
  submit_disabled: boolean
  submitted_at: string | null
  zatca_status: string
  zatca_warnings: ZatcaMessage[]
  zatca_errors: ZatcaMessage[]
  accepted_as_duplicate: boolean
  attempts: number
  next_retry_at: string | null
  last_error: BilingualError | null
  links: { self: string; xml: string | null; cleared_xml: string | null }
  lines: InvoiceLine[]
  submissions: Submission[]
  /** Only in the answer to create / demo: signing failed but the invoice was saved. */
  signing_error?: BilingualError
}
export interface DemoInvoiceInput {
  invoice_type: InvoiceType
  egs_unit_id: number
  lines: { name: string; quantity: string; unit_price: string; tax_category: 'S' }[]
  buyer?: Record<string, string>
}
export interface InvoiceFilters {
  status?: string
  invoice_type?: string
  issue_date_from?: string
  issue_date_to?: string
  search?: string
  page?: number
}

export interface APIKey {
  id: number
  name: string
  mode: 'live' | 'test'
  prefix: string
  is_active: boolean
  last_used_at: string | null
  created_at: string
}
export interface APIKeyCreated extends APIKey {
  key: string
}

export interface WebhookEndpoint {
  id: number
  url: string
  events: string[]
  description: string
  is_active: boolean
  created_at: string
  secret?: string
}
export interface WebhookDelivery {
  id: number
  event: string
  status: 'pending' | 'success' | 'failed'
  attempt_count: number
  response_status_code: number | null
  error: string
  invoice_uuid: string | null
  created_at: string
  delivered_at: string | null
  next_attempt_at: string | null
}
export const WEBHOOK_EVENTS = [
  'invoice.signed',
  'invoice.cleared',
  'invoice.reported',
  'invoice.rejected',
  'invoice.error',
  'invoice.reporting_deadline_approaching',
  'usage.threshold',
] as const

// --- Plans & usage (GET /billing/) -------------------------------------------------------------------------
export interface Plan {
  code: string
  name_ar: string
  name_en: string
  monthly_invoice_quota: number
  max_egs_units: number
  max_api_keys: number
  max_webhooks: number
  price_sar_monthly: string
  price_sar_yearly: string
}
export interface ResourceLimit {
  used: number
  max: number
}
export interface Billing {
  plan: Plan
  status: 'trial' | 'active' | 'past_due' | 'cancelled'
  paid_active: boolean
  current_period_start: string | null
  period_end: string | null
  usage: { period: string; signed: number; quota: number; remaining: number; percent: number; resets_at: string }
  limits: { egs_units: ResourceLimit; api_keys: ResourceLimit; webhooks: ResourceLimit }
  plans: Plan[]
  sales_whatsapp_number: string
}
