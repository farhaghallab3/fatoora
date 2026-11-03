import { api } from './client'
import type {
  APIKey,
  APIKeyCreated,
  Billing,
  ComplianceResponse,
  DemoInvoiceInput,
  DashboardStats,
  EGSUnit,
  InvoiceDetail,
  InvoiceFilters,
  InvoiceListItem,
  Me,
  OnboardingInfo,
  Organization,
  Page,
  RegisterInput,
  TokenPair,
  WebhookDelivery,
  WebhookEndpoint,
} from './types'

const data = <T>(promise: Promise<{ data: T }>): Promise<T> => promise.then((r) => r.data)

// --- Auth / account ------------------------------------------------------------------------------------
export const login = (email: string, password: string) =>
  data(api.post<TokenPair>('/auth/login/', { email, password }, { _skipRefresh: true }))
export const register = (input: RegisterInput) =>
  data(api.post<TokenPair & { organization: Organization }>('/auth/register/', input, { _skipRefresh: true }))
export const getMe = () => data(api.get<Me>('/auth/me/'))
export const getOrganization = () => data(api.get<Organization>('/organization/'))
export const patchOrganization = (body: Partial<Organization>) => data(api.patch<Organization>('/organization/', body))
export const getBilling = () => data(api.get<Billing>('/billing/'))
export const getDashboardStats = () => data(api.get<DashboardStats>('/dashboard/stats/'))

// --- Invoices -------------------------------------------------------------------------------------------
export const listInvoices = (filters: InvoiceFilters) =>
  data(api.get<Page<InvoiceListItem>>('/invoices/', { params: Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== undefined && v !== '')) }))
export const getInvoice = (uuid: string) => data(api.get<InvoiceDetail>(`/invoices/${uuid}/`))
export const submitInvoice = (uuid: string) => data(api.post<{ status: string }>(`/invoices/${uuid}/submit/`))
/** "Send test invoice" (sandbox / simulation, owner/admin): built and sent through the same path as an API invoice. */
export const sendDemoInvoice = (body: DemoInvoiceInput) => data(api.post<InvoiceDetail>('/invoices/demo/', body))
export const retryInvoice = (uuid: string) => data(api.post<{ status: string }>(`/invoices/${uuid}/retry/`))

/** The XML endpoints need the JWT header, so a plain link cannot be used: fetch as a blob and save it. */
export async function downloadXml(uuid: string, kind: 'xml' | 'cleared-xml', filename: string): Promise<void> {
  const response = await api.get<Blob>(`/invoices/${uuid}/${kind}/`, { responseType: 'blob' })
  const url = URL.createObjectURL(response.data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

// --- EGS units & onboarding -------------------------------------------------------------------------------
export const listUnits = () => data(api.get<Page<EGSUnit>>('/egs-units/')).then((p) => p.results)
export const getUnit = (id: number | string) => data(api.get<EGSUnit>(`/egs-units/${id}/`))
export const createUnit = (body: { name: string; invoice_types: string; vat_group_member_tin?: string }) => data(api.post<EGSUnit>('/egs-units/', body))
export const updateUnit = (id: number | string, body: { vat_group_member_tin?: string; name?: string }) => data(api.patch<EGSUnit>(`/egs-units/${id}/`, body))
export const getOnboarding = (id: number | string) => data(api.get<OnboardingInfo>(`/egs-units/${id}/onboarding/`))
export const generateCsr = (id: number | string) => data(api.post<{ status: string; csr: string }>(`/egs-units/${id}/generate-csr/`, {}))
export const requestComplianceCsid = (id: number | string, otp: string) =>
  data(api.post<{ status: string }>(`/egs-units/${id}/compliance-csid/`, { otp }))
export const runComplianceChecks = (id: number | string) =>
  data(api.post<ComplianceResponse>(`/egs-units/${id}/compliance-checks/`))
export const requestProductionCsid = (id: number | string) =>
  data(api.post<{ status: string; onboarded_at: string }>(`/egs-units/${id}/production-csid/`))
export const resumeQueue = (id: number | string) => data(api.post<EGSUnit>(`/egs-units/${id}/resume-queue/`))

// --- API keys ----------------------------------------------------------------------------------------------
export const listApiKeys = () => data(api.get<Page<APIKey>>('/api-keys/')).then((p) => p.results)
export const createApiKey = (name: string) => data(api.post<APIKeyCreated>('/api-keys/', { name }))
export const revokeApiKey = (id: number) => api.delete(`/api-keys/${id}/`).then(() => undefined)

// --- Webhooks -----------------------------------------------------------------------------------------------
export const listWebhooks = () => data(api.get<Page<WebhookEndpoint>>('/webhooks/')).then((p) => p.results)
export const createWebhook = (body: { url: string; events: string[]; description: string }) =>
  data(api.post<WebhookEndpoint>('/webhooks/', body))
export const patchWebhook = (id: number, body: Partial<WebhookEndpoint>) => data(api.patch<WebhookEndpoint>(`/webhooks/${id}/`, body))
export const deleteWebhook = (id: number) => api.delete(`/webhooks/${id}/`).then(() => undefined)
export const testWebhook = (id: number) => data(api.post<WebhookDelivery>(`/webhooks/${id}/test/`))
export const listDeliveries = (id: number, page = 1) =>
  data(api.get<Page<WebhookDelivery>>(`/webhooks/${id}/deliveries/`, { params: { page } }))
