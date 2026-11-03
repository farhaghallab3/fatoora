import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import type { DashboardStats, Environment, InvoiceDetail, Organization, Role } from '../api/types'
import { SandboxVatBanner } from '../components/layout/SandboxVatBanner'
import { ZatcaMessageText } from '../components/ui/ZatcaMessageText'
import { SANDBOX_TEST_VAT } from '../lib/sandbox'
import { makeAuth, renderApp, useLanguage } from '../test/utils'
import DashboardPage from './DashboardPage'
import InvoiceDetailPage from './InvoiceDetailPage'
import OnboardingPage from './OnboardingPage'
import RegisterPage from './RegisterPage'
import SettingsPage from './SettingsPage'

vi.mock('../api/services')
import * as services from '../api/services'

const auth = (role: Role = 'owner', environment: Environment = 'sandbox', vat = '300000000000003') => {
  const state = makeAuth(role)
  state.organization = { ...state.organization!, environment, vat_number: vat }
  return state
}

beforeEach(async () => {
  vi.resetAllMocks()
  await useLanguage('en')
})

describe('sandbox VAT guard', () => {
  it('shows only for a sandbox organization whose VAT is not the test VAT', () => {
    const cases: [Environment, string, boolean][] = [
      ['sandbox', '300000000000003', true],
      ['sandbox', SANDBOX_TEST_VAT, false],
      ['simulation', '300000000000003', false],
      ['production', '300000000000003', false],
    ]
    for (const [environment, vat, visible] of cases) {
      const { unmount } = renderApp(<SandboxVatBanner />, { auth: auth('owner', environment, vat) })
      expect(screen.queryByTestId('sandbox-vat-banner') !== null, `${environment} ${vat}`).toBe(visible)
      unmount()
    }
  })

  it('explains the problem in Arabic and English, with the test number', async () => {
    renderApp(<SandboxVatBanner />, { auth: auth() })
    expect(screen.getByText(/only works with the test VAT number/)).toBeInTheDocument()
    expect(screen.getByText(/399999999900003 only/)).toBeInTheDocument()
    expect(screen.getByText(/certificate-permissions/)).toBeInTheDocument()
    await useLanguage('ar')
    expect(await screen.findByText('بيئة التجربة تعمل بالرقم الضريبي التجريبي فقط')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'استخدم الرقم الضريبي التجريبي' })).toBeInTheDocument()
  })

  it('owner/admin: one click switches the organization to the test VAT', async () => {
    vi.mocked(services.patchOrganization).mockResolvedValue({ vat_number: SANDBOX_TEST_VAT } as Organization)
    const state = auth('admin')
    state.reloadMe = vi.fn().mockResolvedValue(undefined)
    renderApp(<SandboxVatBanner />, { auth: state })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Use the test VAT number' }))
    await waitFor(() => expect(services.patchOrganization).toHaveBeenCalledWith({ vat_number: SANDBOX_TEST_VAT }))
    await waitFor(() => expect(state.reloadMe).toHaveBeenCalled())
  })

  it('a viewer sees the warning but has no button', () => {
    renderApp(<SandboxVatBanner />, { auth: auth('viewer') })
    expect(screen.getByTestId('sandbox-vat-banner')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /test VAT/ })).not.toBeInTheDocument()
  })

  it('is shown on the dashboard and in the onboarding wizard, and never blocks them', async () => {
    const zero = { draft: 0, validated: 0, signed: 0, submitting: 0, submitted: 0, cleared: 0, reported: 0, rejected: 0, error: 0, total: 0 }
    vi.mocked(services.getDashboardStats).mockResolvedValue({
      generated_at: '2026-11-03T00:00:00Z', counts: { today: zero, last_7_days: zero, last_30_days: zero },
      needs_attention: { rejected_count: 0, error_count: 0, rejected: [], error: [] }, reporting_deadline: { threshold_hours: 20, limit_hours: 24, count: 0, invoices: [] },
      certificates: [], paused_queues: [], egs_units: { total: 1, onboarded: 1 },
    } as DashboardStats)
    const dashboard = renderApp(<DashboardPage />, { auth: auth() })
    expect(await screen.findByTestId('sandbox-vat-banner')).toBeInTheDocument()
    dashboard.unmount()

    vi.mocked(services.listUnits).mockResolvedValue([])
    renderApp(<Routes><Route path="/onboarding" element={<OnboardingPage />} /></Routes>, { route: '/onboarding', auth: auth() })
    expect(await screen.findByTestId('sandbox-vat-banner')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Create unit and continue' })).toBeEnabled()
  })
})

describe('ZATCA messages: Arabic explanation and how-to-fix hint', () => {
  const known = {
    code: 'BR-KSA-F-13', category: 'KSA', message_en: 'The other seller ID must be 10 digits.',
    message_ar: 'معرّف البائع أو المشتري الآخر غير صحيح: يجب أن يتكوّن السجل التجاري من 10 أرقام بالضبط.',
    hint_ar: 'صحّح رقم السجل التجاري في الإعدادات.', hint_en: 'Correct the CRN in Settings.',
  }

  it('Arabic: explanation, hint, and ZATCA\'s English underneath in small grey type', async () => {
    await useLanguage('ar')
    renderApp(<ZatcaMessageText item={known} lang="ar" />)
    expect(screen.getByText(known.message_ar)).toBeInTheDocument()
    expect(screen.getByTestId('zatca-hint')).toHaveTextContent('كيف أصلحها: صحّح رقم السجل التجاري في الإعدادات.')
    const original = screen.getByText(known.message_en)
    expect(original).toHaveClass('text-xs', 'text-slate-500')
    expect(original).toHaveAttribute('dir', 'ltr')
  })

  it('English: ZATCA text, the English hint, no duplicate line', () => {
    renderApp(<ZatcaMessageText item={known} lang="en" />)
    expect(screen.getAllByText(known.message_en)).toHaveLength(1)
    expect(screen.getByTestId('zatca-hint')).toHaveTextContent('How to fix: Correct the CRN in Settings.')
  })

  it('unknown codes keep the generic fallback, with no hint', async () => {
    await useLanguage('ar')
    const unknown = { code: 'NEW-CODE', category: 'X', message_en: 'Something odd', message_ar: 'رفضت الهيئة المستند أو نبّهت إلى الملاحظة (NEW-CODE). النص الإنجليزي من الهيئة: Something odd', hint_ar: '', hint_en: '' }
    renderApp(<ZatcaMessageText item={unknown} lang="ar" />)
    expect(screen.getByText(/رفضت الهيئة المستند/)).toBeInTheDocument()
    expect(screen.queryByTestId('zatca-hint')).not.toBeInTheDocument()
  })

  it('the invoice page shows them for rejected invoices', async () => {
    await useLanguage('ar')
    vi.mocked(services.getInvoice).mockResolvedValue({
      uuid: 'u-1', external_id: 'E', invoice_number: 'INV-1', invoice_type: 'standard', document_type: 'invoice', issue_date: '2026-11-02', issue_time: '14:30:00', currency: 'SAR',
      payable_amount: '46.00', tax_amount: '6.00', status: 'rejected', created_at: '2026-11-02T11:30:00Z', updated_at: '2026-11-02T11:31:00Z', buyer: null,
      line_extension_amount: '40.00', allowance_total: '0.00', tax_exclusive_amount: '40.00', tax_inclusive_amount: '46.00', icv: 1, invoice_hash: 'H', qr_code: '', cleared_qr_code: '',
      signed_at: null, submit_requested_at: null, submit_disabled: false, submitted_at: null, zatca_status: 'ERROR', zatca_warnings: [], zatca_errors: [known],
      accepted_as_duplicate: false, attempts: 1, next_retry_at: null, last_error: null, links: { self: 'x', xml: null, cleared_xml: null }, lines: [], submissions: [],
    } as InvoiceDetail)
    renderApp(<Routes><Route path="/invoices/:uuid" element={<InvoiceDetailPage />} /></Routes>, { route: '/invoices/u-1', auth: auth() })
    expect(await screen.findByText(known.message_ar)).toBeInTheDocument()
    expect(screen.getByTestId('zatca-hint')).toBeInTheDocument()
    expect(screen.getByText(known.message_en)).toBeInTheDocument()
  })
})

describe('CRN must be exactly 10 digits', () => {
  const organization: Organization = {
    id: 1, name: 'Acme', name_ar: 'أكمي', vat_number: '300000000000003', commercial_registration_number: '1010010000', street: 'King Fahd Road', building_number: '1234',
    additional_number: '5678', city: 'Riyadh', district: 'Olaya', province: 'Riyadh Region', postal_code: '12345', country_code: 'SA', short_address: '', industry: 'Retail', environment: 'sandbox',
  }

  it('Settings: the CRN is editable, non-digits are dropped, and fewer than 10 digits is refused before saving', async () => {
    vi.mocked(services.getOrganization).mockResolvedValue(organization)
    vi.mocked(services.patchOrganization).mockResolvedValue(organization)
    const user = userEvent.setup()
    renderApp(<SettingsPage />, { auth: auth() })
    const crn = await screen.findByLabelText('Commercial registration number')
    await user.clear(crn)
    await user.type(crn, '10a10-0100 0')
    expect(crn).toHaveValue('101001000') // letters, dashes and spaces never get in
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('The commercial registration number must be 10 digits')).toBeInTheDocument()
    expect(services.patchOrganization).not.toHaveBeenCalled()
    await user.type(crn, '1')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(services.patchOrganization).toHaveBeenCalledWith(expect.objectContaining({ commercial_registration_number: '1010010001' })))
  })

  it('Settings: the VAT number is editable only in the sandbox', async () => {
    vi.mocked(services.getOrganization).mockResolvedValue(organization)
    const sandbox = renderApp(<SettingsPage />, { auth: auth() })
    expect(await screen.findByLabelText('VAT number')).toBeInTheDocument()
    sandbox.unmount()
    vi.mocked(services.getOrganization).mockResolvedValue({ ...organization, environment: 'simulation' })
    renderApp(<SettingsPage />, { auth: auth('owner', 'simulation') })
    await screen.findByLabelText('Commercial registration number')
    expect(screen.queryByLabelText('VAT number')).not.toBeInTheDocument()
  })

  it('Register: the CRN field accepts digits only, at most 10', async () => {
    renderApp(<RegisterPage />)
    const crn = await screen.findByLabelText('Commercial registration number')
    await userEvent.setup().type(crn, '1010 0a1-0000999')
    expect(crn).toHaveValue('1010010000')
  })
})
