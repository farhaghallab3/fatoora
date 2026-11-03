import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { AuthProvider } from '../auth/AuthProvider'
import { useAuth } from '../auth/useAuth'
import type { DashboardStats, InvoiceDetail, InvoiceStatus, Me } from '../api/types'
import { tokens, orgStore } from '../lib/storage'
import { makeAuth, renderApp, useLanguage } from '../test/utils'
import DashboardPage from './DashboardPage'
import InvoiceDetailPage from './InvoiceDetailPage'

vi.mock('../api/services')
import * as services from '../api/services'

const invoice = (status: InvoiceStatus, extra: Partial<InvoiceDetail> = {}): InvoiceDetail => ({
  uuid: 'u-1', external_id: 'EXT-1', invoice_number: 'INV-0001', invoice_type: 'simplified', document_type: 'invoice', issue_date: '2026-11-02', issue_time: '14:30:00',
  currency: 'SAR', payable_amount: '46.00', tax_amount: '6.00', status, created_at: '2026-11-02T11:30:00Z', updated_at: '2026-11-02T11:31:00Z', buyer: null,
  line_extension_amount: '40.00', allowance_total: '0.00', tax_exclusive_amount: '40.00', tax_inclusive_amount: '46.00', icv: 1, invoice_hash: 'HASH=', qr_code: 'AQxBY21l',
  cleared_qr_code: '', signed_at: '2026-11-02T11:30:01Z', submit_requested_at: '2026-11-02T11:30:01Z', submit_disabled: false, submitted_at: null, zatca_status: '',
  zatca_warnings: [], zatca_errors: [], accepted_as_duplicate: false, attempts: 0, next_retry_at: null, last_error: null,
  links: { self: 'http://x/api/v1/invoices/u-1/', xml: 'http://x/xml/', cleared_xml: null },
  lines: [{ line_number: 1, name: 'Coffee', quantity: '2', unit_price: '10.00', discount: '0.00', tax_category: 'S', tax_percent: '15.00', line_extension_amount: '20.00', tax_amount: '3.00', rounding_amount: '23.00' }],
  submissions: [], ...extra,
})

const stats = (over: Partial<DashboardStats> = {}): DashboardStats => {
  const zero = { draft: 0, validated: 0, signed: 0, submitting: 0, submitted: 0, cleared: 4, reported: 9, rejected: 1, error: 2, total: 16 }
  return {
    generated_at: '2026-11-03T00:00:00Z', counts: { today: zero, last_7_days: { ...zero, total: 40 }, last_30_days: { ...zero, total: 90 } },
    needs_attention: { rejected_count: 1, error_count: 2, rejected: [], error: [] },
    reporting_deadline: { threshold_hours: 20, limit_hours: 24, count: 0, invoices: [] },
    certificates: [], paused_queues: [], egs_units: { total: 1, onboarded: 1 }, ...over,
  }
}

const openInvoice = (status: InvoiceStatus, role: 'owner' | 'viewer', extra: Partial<InvoiceDetail> = {}) => {
  vi.mocked(services.getInvoice).mockResolvedValue(invoice(status, extra))
  return renderApp(<Routes><Route path="/invoices/:uuid" element={<InvoiceDetailPage />} /></Routes>, { route: '/invoices/u-1', auth: makeAuth(role) })
}

beforeEach(async () => {
  await useLanguage('en')
})

describe('invoice detail is role-aware', () => {
  it('owners see Retry for an invoice in error, and it calls the retry endpoint', async () => {
    vi.mocked(services.retryInvoice).mockResolvedValue({ status: 'submitting' })
    const user = userEvent.setup()
    openInvoice('error', 'owner')
    await user.click(await screen.findByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(services.retryInvoice).toHaveBeenCalledWith('u-1'))
  })

  it('viewers never see Retry or Send', async () => {
    openInvoice('error', 'viewer')
    await screen.findByText('INV-0001')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Send to ZATCA' })).not.toBeInTheDocument()
  })

  it.each(['reported', 'cleared', 'rejected', 'signed', 'submitting'] as const)('Retry is only for the error status, not for %s', async (status) => {
    openInvoice(status, 'owner')
    await screen.findByText('INV-0001')
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('a validated invoice can be sent by owners', async () => {
    openInvoice('validated', 'owner')
    expect(await screen.findByRole('button', { name: 'Send to ZATCA' })).toBeInTheDocument()
  })

  it('shows the timeline, the QR as an image and ZATCA errors in Arabic', async () => {
    await useLanguage('ar')
    openInvoice('rejected', 'owner', {
      zatca_errors: [{ code: 'invalid-invoice-hash', category: 'X', message_en: 'bad hash', message_ar: 'قيمة هاش الفاتورة لا تطابق محتوى الفاتورة.' }],
    })
    expect(await screen.findByText('قيمة هاش الفاتورة لا تطابق محتوى الفاتورة.')).toBeInTheDocument()
    expect(screen.getByTestId('timeline').querySelectorAll('li')).toHaveLength(4)
    expect(screen.getByTestId('timeline').querySelector('[data-step="final"]')).toHaveAttribute('data-reached', 'true')
    await waitFor(() => expect(screen.getByRole('img', { name: 'رمز QR للفاتورة الموقّعة' })).toHaveAttribute('src', expect.stringMatching(/^data:image\/png/)))
  })

  it('offers both downloads for a cleared standard invoice', async () => {
    openInvoice('cleared', 'owner', { invoice_type: 'standard', cleared_qr_code: 'ZATCAQR', links: { self: 'x', xml: 'http://x/xml/', cleared_xml: 'http://x/cleared/' } })
    expect(await screen.findByRole('button', { name: 'Signed XML' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cleared XML (from ZATCA)' })).toBeInTheDocument()
    expect(screen.getByText('QR issued by ZATCA')).toBeInTheDocument()
  })
})

describe('dashboard', () => {
  it('shows the counts for the selected period', async () => {
    vi.mocked(services.getDashboardStats).mockResolvedValue(stats())
    const user = userEvent.setup()
    renderApp(<DashboardPage />)
    expect(await screen.findByTestId('count-total')).toHaveTextContent('16')
    expect(screen.getByTestId('count-reported')).toHaveTextContent('9')
    await user.click(screen.getByRole('tab', { name: 'Last 7 days' }))
    expect(screen.getByTestId('count-total')).toHaveTextContent('40')
  })

  it('shows the reporting-deadline alert, the certificate warning and the paused queue with a resume button for admins', async () => {
    vi.mocked(services.getDashboardStats).mockResolvedValue(stats({
      reporting_deadline: { threshold_hours: 20, limit_hours: 24, count: 1, invoices: [{ uuid: 'u1', invoice_number: 'INV-9', external_id: 'e', invoice_type: 'simplified', status: 'submitting', payable_amount: '10', updated_at: '2026-11-02T00:00:00Z', signed_at: null, error: null, last_error: null, hours_since_signed: 21.5 }] },
      certificates: [{ egs_unit_id: 1, name: 'Main POS', expires_at: '2026-11-10T00:00:00Z', days_left: 7, state: 'expiring' }],
      paused_queues: [{ egs_unit_id: 1, name: 'Main POS', reason: 'ZATCA answered 401', paused_at: '2026-11-02T00:00:00Z', credentials_need_attention: true }],
    }))
    vi.mocked(services.resumeQueue).mockResolvedValue({} as never)
    const user = userEvent.setup()
    renderApp(<DashboardPage />)
    expect(await screen.findByText(/Simplified invoices close to their reporting deadline/)).toBeInTheDocument()
    expect(screen.getByText('INV-9')).toBeInTheDocument()
    expect(screen.getByText('Certificates expiring soon')).toBeInTheDocument()
    expect(screen.getByText('Submission queue paused')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Resume queue' }))
    await waitFor(() => expect(services.resumeQueue).toHaveBeenCalledWith(1))
  })

  it('viewers see the paused queue but cannot resume it', async () => {
    vi.mocked(services.getDashboardStats).mockResolvedValue(stats({ paused_queues: [{ egs_unit_id: 1, name: 'Main POS', reason: '', paused_at: '2026-11-02T00:00:00Z', credentials_need_attention: true }] }))
    renderApp(<DashboardPage />, { auth: makeAuth('viewer') })
    expect(await screen.findByText('Submission queue paused')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Resume queue' })).not.toBeInTheDocument()
  })

  it('points to onboarding when no unit is connected yet', async () => {
    vi.mocked(services.getDashboardStats).mockResolvedValue(stats({ egs_units: { total: 0, onboarded: 0 } }))
    renderApp(<DashboardPage />)
    expect(await screen.findByRole('link', { name: 'Start onboarding' })).toHaveAttribute('href', '/onboarding')
  })
})

describe('AuthProvider', () => {
  const me = (role: 'owner' | 'viewer'): Me => ({
    user: { id: 1, email: 'a@b.sa', first_name: '', last_name: '' },
    organizations: [{ id: 5, name: 'Acme', name_ar: 'أكمي', vat_number: '300000000000003', environment: 'production', role, can_write: role === 'owner' }],
    current_organization_id: 5,
  })

  function Probe() {
    const auth = useAuth()
    return <div>{auth.status}|{auth.organization?.environment}|{String(auth.canWrite)}<button onClick={auth.logout}>out</button></div>
  }
  const mount = () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(<QueryClientProvider client={client}><AuthProvider><Probe /></AuthProvider></QueryClientProvider>)
  }

  it('without tokens the user is anonymous and no request is made', () => {
    mount()
    expect(screen.getByText(/^anonymous/)).toBeInTheDocument()
    expect(services.getMe).not.toHaveBeenCalled()
  })

  it('with tokens it loads /auth/me/, remembers the organization header and derives the write permission', async () => {
    tokens.set('a', 'r')
    vi.mocked(services.getMe).mockResolvedValue(me('owner'))
    mount()
    expect(await screen.findByText('authenticated|production|true')).toBeInTheDocument()
    expect(orgStore.get()).toBe('5')
  })

  it('a viewer cannot write', async () => {
    tokens.set('a', 'r')
    vi.mocked(services.getMe).mockResolvedValue(me('viewer'))
    mount()
    expect(await screen.findByText('authenticated|production|false')).toBeInTheDocument()
  })

  it('logout clears the tokens and the organization', async () => {
    tokens.set('a', 'r')
    vi.mocked(services.getMe).mockResolvedValue(me('owner'))
    const user = userEvent.setup()
    mount()
    await screen.findByText(/^authenticated/)
    await user.click(screen.getByText('out'))
    expect(screen.getByText(/^anonymous/)).toBeInTheDocument()
    expect(tokens.getAccess()).toBeNull()
    expect(orgStore.get()).toBeNull()
  })

  it('an unusable stored token falls back to anonymous', async () => {
    tokens.set('bad', 'bad')
    vi.mocked(services.getMe).mockRejectedValue(new Error('401'))
    mount()
    await waitFor(() => expect(screen.getByText(/^anonymous/)).toBeInTheDocument())
  })
})
