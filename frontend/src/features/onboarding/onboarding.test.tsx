import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import type { EGSUnit, Environment, OnboardingInfo, OnboardingStatus } from '../../api/types'
import OnboardingPage from '../../pages/OnboardingPage'
import { makeAuth, renderApp, useLanguage } from '../../test/utils'
import { Stepper } from './Stepper'
import { expectedChecks, STEPS, stepForStatus, stepStates } from './steps'

vi.mock('../../api/services')
import * as services from '../../api/services'

const unit = (status: OnboardingStatus, extra: Partial<EGSUnit> = {}): EGSUnit => ({
  id: 1, name: 'Riyadh Branch', common_name: '', vat_group_member_tin: '', serial_number: 's', invoice_types: 'both', onboarding_status: status, onboarding_error: null,
  onboarded_at: null, certificate_expires_at: null, icv_counter: 0, has_private_key: true, has_compliance_csid: false, has_production_csid: false,
  credentials_need_attention: false, queue_paused_at: null, queue_pause_reason: '', is_active: true, created_at: '2026-11-01T00:00:00Z', ...extra,
})
const info = (status: OnboardingStatus, has_csr = true): OnboardingInfo => ({
  status, has_csr, has_compliance_csid: false, has_production_csid: false, certificate_expires_at: null, onboarded_at: null, last_error: null, logs: [],
})

describe('stepForStatus (where the wizard resumes)', () => {
  it.each([
    [null, false, 'create'],
    [undefined, false, 'create'],
    ['not_started', false, 'csr'],
    ['csr_generated', true, 'otp'],
    ['compliance_csid', true, 'checks'],
    ['compliance_checked', true, 'production'],
    ['production_csid', true, 'done'],
  ] as const)('%s -> %s', (status, hasCsr, step) => {
    expect(stepForStatus(status, hasCsr)).toBe(step)
  })

  it('a failed step goes back to the OTP when a CSR exists, else to the CSR step', () => {
    expect(stepForStatus('failed', true)).toBe('otp')
    expect(stepForStatus('failed', false)).toBe('csr')
  })

  it('the steps are in the documented order', () => {
    expect([...STEPS]).toEqual(['create', 'csr', 'otp', 'checks', 'production', 'done'])
  })
})

describe('stepStates', () => {
  it('marks earlier steps done, the current one current, later ones upcoming', () => {
    expect(stepStates('otp').map((s) => s.state)).toEqual(['done', 'done', 'current', 'upcoming', 'upcoming', 'upcoming'])
  })
  it('the last step counts as done once reached (it is a celebration, not a task)', () => {
    expect(stepStates('done').every((s) => s.state === 'done')).toBe(true)
  })
})

describe('expectedChecks', () => {
  it('is 6 documents for both types and 3 for one type', () => {
    expect(expectedChecks('both')).toHaveLength(6)
    expect(expectedChecks('standard_only')).toEqual(['standard_invoice', 'standard_credit_note', 'standard_debit_note'])
    expect(expectedChecks('simplified_only')).toEqual(['simplified_invoice', 'simplified_credit_note', 'simplified_debit_note'])
  })
})

describe('Stepper', () => {
  beforeEach(() => useLanguage('en'))

  it('exposes the current step to assistive tech and styles done / upcoming steps', () => {
    renderApp(<Stepper current="checks" />)
    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(6)
    expect(items.map((i) => i.getAttribute('data-state'))).toEqual(['done', 'done', 'done', 'current', 'upcoming', 'upcoming'])
    expect(screen.getByText('Compliance checks').closest('li')).toHaveAttribute('aria-current', 'step')
  })
})

describe('OnboardingPage resumes in the right place', () => {
  beforeEach(async () => {
    await useLanguage('en')
    vi.mocked(services.listUnits).mockResolvedValue([])
  })

  const open = (status: OnboardingStatus, hasCsr = true, environment: Environment = 'sandbox') => {
    vi.mocked(services.getUnit).mockResolvedValue(unit(status))
    vi.mocked(services.getOnboarding).mockResolvedValue(info(status, hasCsr))
    const auth = makeAuth()
    auth.organization = { ...auth.organization!, environment }
    return renderApp(<Routes><Route path="/onboarding/:unitId" element={<OnboardingPage />} /></Routes>, { route: '/onboarding/1', auth })
  }
  const currentStep = () => document.querySelector('[data-state="current"]')?.getAttribute('data-step')

  it.each([
    ['not_started', 'csr', 'Generate the certificate request (CSR)'],
    ['csr_generated', 'otp', 'Enter the OTP from the Fatoora portal'],
    ['compliance_csid', 'checks', 'Compliance checks'],
    ['compliance_checked', 'production', 'Get the Production CSID'],
  ] as const)('status %s shows step %s', async (status, step, heading) => {
    open(status)
    await screen.findByRole('heading', { name: heading })
    expect(currentStep()).toBe(step)
  })

  it('a finished unit shows the celebration', async () => {
    open('production_csid')
    await screen.findByText('Congratulations, you are connected!')
    expect(screen.getByRole('link', { name: 'Create an API key' })).toHaveAttribute('href', '/keys')
  })

  it('with no unit at all it starts at "create"', async () => {
    renderApp(<Routes><Route path="/onboarding" element={<OnboardingPage />} /></Routes>, { route: '/onboarding' })
    await screen.findByRole('heading', { name: 'Create your EGS unit' })
    expect(currentStep()).toBe('create')
  })

  it('requests the compliance CSID with the OTP, validates it first, and shows the backend error in Arabic', async () => {
    await useLanguage('ar')
    open('csr_generated')
    const user = userEvent.setup()
    await screen.findByRole('heading', { name: 'أدخل رمز التحقق من بوابة فاتورة' })
    const otp = screen.getByLabelText('رمز التحقق (OTP)')
    await user.type(otp, '12')
    await user.click(screen.getByRole('button', { name: 'طلب شهادة الامتثال' }))
    expect(await screen.findByText('رمز التحقق يتكون من 6 أرقام')).toBeInTheDocument()
    expect(services.requestComplianceCsid).not.toHaveBeenCalled()

    const { AxiosError } = await import('axios')
    vi.mocked(services.requestComplianceCsid).mockRejectedValue(
      new AxiosError('bad', 'ERR_BAD_REQUEST', undefined, {}, {
        status: 400, statusText: '', headers: {}, config: {} as never,
        data: { code: 'zatca_invalid_otp', message_en: 'ZATCA rejected the OTP.', message_ar: 'رفضت الهيئة رمز التحقق.', zatca: { status_code: 400, code: 'Invalid-OTP', message: 'OTP is expired' } },
      }),
    )
    await user.clear(otp)
    await user.type(otp, '123456')
    await user.click(screen.getByRole('button', { name: 'طلب شهادة الامتثال' }))
    await waitFor(() => expect(services.requestComplianceCsid).toHaveBeenCalledWith(1, '123456'))
    expect(await screen.findByText(/رفضت الهيئة رمز التحقق/)).toBeInTheDocument()
    expect(screen.getByText(/رد الهيئة: OTP is expired/)).toBeInTheDocument()
  })

  it('shows the sandbox OTP hint in the sandbox', async () => {
    open('csr_generated')
    await screen.findByText(/accepts the code 123345/)
  })

  it.each(['simulation', 'production'] as const)('hides the sandbox OTP hint in %s (there the OTP comes from the Fatoora portal)', async (environment) => {
    open('csr_generated', true, environment)
    await screen.findByRole('button', { name: 'Request compliance CSID' }) // the OTP step is on screen
    expect(screen.queryByText(/123345/)).not.toBeInTheDocument()
  })

  it('the compliance checks show every document with its result', async () => {
    open('compliance_csid')
    vi.mocked(services.runComplianceChecks).mockResolvedValue({
      status: 'compliance_checked', passed: true,
      results: expectedChecks('both').map((document, i) => ({ document, uuid: String(i), passed: true, status: i === 1 ? 'WARNING' : 'PASS', http_status: 200, warnings: i === 1 ? [{ code: 'W' }] : [], errors: [] })),
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start the checks' }))
    const list = screen.getByTestId('checks-list')
    await waitFor(() => expect(within(list).getAllByRole('listitem').filter((li) => li.getAttribute('data-state') === 'passed' || li.getAttribute('data-state') === 'warning')).toHaveLength(6), { timeout: 4000 })
    expect(within(list).getAllByRole('listitem')[1]).toHaveAttribute('data-state', 'warning')
    expect(screen.getByText('All checks passed.')).toBeInTheDocument()
  })

  it('a failed check shows ZATCA\'s message and lets the user run the checks again', async () => {
    open('compliance_csid')
    const { AxiosError } = await import('axios')
    vi.mocked(services.runComplianceChecks).mockRejectedValue(
      new AxiosError('bad', 'ERR_BAD_REQUEST', undefined, {}, {
        status: 400, statusText: '', headers: {}, config: {} as never,
        data: {
          code: 'compliance_checks_failed', message_en: 'rejected', message_ar: 'مرفوض',
          results: expectedChecks('both').map((document, i) => ({ document, uuid: String(i), passed: i !== 3, status: i === 3 ? 'ERROR' : 'PASS', http_status: i === 3 ? 400 : 200, warnings: [], errors: i === 3 ? [{ code: 'BR-KSA-17', message: 'Something is wrong' }] : [] })),
        },
      }),
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Start the checks' }))
    expect(await screen.findByText('Some checks did not pass', undefined, { timeout: 4000 })).toBeInTheDocument()
    expect(screen.getByText(/BR-KSA-17/)).toBeInTheDocument()
    expect(document.querySelector('[data-check="simplified_invoice"]')).toHaveAttribute('data-state', 'failed')
    expect(screen.getByRole('button', { name: 'Run the checks again' })).toBeEnabled()
  })

  it('viewers cannot press the onboarding buttons', async () => {
    vi.mocked(services.getUnit).mockResolvedValue(unit('not_started'))
    vi.mocked(services.getOnboarding).mockResolvedValue(info('not_started', false))
    renderApp(<Routes><Route path="/onboarding/:unitId" element={<OnboardingPage />} /></Routes>, { route: '/onboarding/1', auth: makeAuth('viewer') })
    expect(await screen.findByRole('button', { name: 'Generate request' })).toBeDisabled()
    expect(screen.getByText('Finishing onboarding needs the owner or admin role.')).toBeInTheDocument()
  })

  describe('VAT groups (11th digit of the VAT number is 1)', () => {
    const GROUP_VAT = '399999999910003'
    const withVat = (vat: string) => {
      const auth = makeAuth()
      auth.organization = { ...auth.organization!, vat_number: vat }
      return auth
    }

    it('create step: the member TIN field is shown only for a VAT group, and it is required', async () => {
      vi.mocked(services.listUnits).mockResolvedValue([])
      const user = userEvent.setup()
      const { unmount } = renderApp(<Routes><Route path="/onboarding" element={<OnboardingPage />} /></Routes>, { route: '/onboarding', auth: withVat('300000000000003') })
      await screen.findByRole('button', { name: 'Create unit and continue' })
      expect(screen.queryByLabelText(/VAT group member TIN/)).not.toBeInTheDocument()
      unmount()

      vi.mocked(services.createUnit).mockResolvedValue(unit('not_started', { vat_group_member_tin: '3123456789' }))
      renderApp(<Routes><Route path="/onboarding" element={<OnboardingPage />} /></Routes>, { route: '/onboarding', auth: withVat(GROUP_VAT) })
      const field = await screen.findByLabelText('VAT group member TIN (10 digits)')
      expect(screen.getByText(/VAT group is a set of related companies/)).toBeInTheDocument()
      await user.type(screen.getByLabelText('Unit name'), 'Branch')
      await user.click(screen.getByRole('button', { name: 'Create unit and continue' }))
      expect(await screen.findByText('This field is required')).toBeInTheDocument() // empty TIN
      expect(services.createUnit).not.toHaveBeenCalled()
      await user.type(field, '12345')
      await user.click(screen.getByRole('button', { name: 'Create unit and continue' }))
      expect(await screen.findByText("The member's TIN must be 10 digits")).toBeInTheDocument() // too short
      expect(services.createUnit).not.toHaveBeenCalled()
      await user.clear(field)
      await user.type(field, '3123456789')
      await user.click(screen.getByRole('button', { name: 'Create unit and continue' }))
      await waitFor(() => expect(services.createUnit).toHaveBeenCalledWith({ name: 'Branch', invoice_types: 'both', vat_group_member_tin: '3123456789' }))
    })

    it('CSR step: a unit created without the TIN gets an inline fix (no dead-end, no raw field name), then the request can be generated', async () => {
      const stale = { code: 'vat_group_tin_required', message_en: 'Set vat_group_member_tin to the 10-digit TIN.', message_ar: 'أدخل الرقم في الحقل vat_group_member_tin' }
      let current = unit('not_started', { onboarding_error: stale })
      vi.mocked(services.getUnit).mockImplementation(async () => current)
      vi.mocked(services.getOnboarding).mockResolvedValue(info('not_started', false))
      vi.mocked(services.updateUnit).mockImplementation(async (_id, body) => {
        current = { ...current, vat_group_member_tin: body.vat_group_member_tin ?? '', onboarding_error: null } // the backend clears the stale error
        return current
      })
      vi.mocked(services.generateCsr).mockResolvedValue({ status: 'csr_generated', csr: 'PEM' })
      const user = userEvent.setup()
      renderApp(<Routes><Route path="/onboarding/:unitId" element={<OnboardingPage />} /></Routes>, { route: '/onboarding/1', auth: withVat(GROUP_VAT) })

      expect(await screen.findByTestId('vat-group-fix')).toBeInTheDocument()
      expect(screen.getByText("The member's TIN is missing")).toBeInTheDocument()
      expect(document.body.textContent).not.toContain('vat_group_member_tin') // the stored raw message is never shown
      const generate = screen.getByRole('button', { name: 'Generate request' })
      expect(generate).toBeDisabled()

      await user.type(screen.getByLabelText('VAT group member TIN (10 digits)'), '31234')
      await user.click(screen.getByRole('button', { name: 'Save the number' }))
      expect(await screen.findByText("The member's TIN must be 10 digits")).toBeInTheDocument()
      expect(services.updateUnit).not.toHaveBeenCalled()

      await user.type(screen.getByLabelText('VAT group member TIN (10 digits)'), '56789')
      await user.click(screen.getByRole('button', { name: 'Save the number' }))
      await waitFor(() => expect(services.updateUnit).toHaveBeenCalledWith(1, { vat_group_member_tin: '3123456789' }))
      await waitFor(() => expect(screen.queryByTestId('vat-group-fix')).not.toBeInTheDocument())
      const again = screen.getByRole('button', { name: 'Generate request' })
      expect(again).toBeEnabled()
      await user.click(again)
      await waitFor(() => expect(services.generateCsr).toHaveBeenCalledWith(1))
    })

    it('CSR step: no TIN field for a normal organization, nor for a VAT-group unit that already has its TIN', async () => {
      vi.mocked(services.getOnboarding).mockResolvedValue(info('not_started', false))
      vi.mocked(services.getUnit).mockResolvedValue(unit('not_started'))
      const first = renderApp(<Routes><Route path="/onboarding/:unitId" element={<OnboardingPage />} /></Routes>, { route: '/onboarding/1', auth: withVat('300000000000003') })
      expect(await screen.findByRole('button', { name: 'Generate request' })).toBeEnabled()
      expect(screen.queryByTestId('vat-group-fix')).not.toBeInTheDocument()
      first.unmount()

      vi.mocked(services.getUnit).mockResolvedValue(unit('not_started', { vat_group_member_tin: '3123456789' }))
      renderApp(<Routes><Route path="/onboarding/:unitId" element={<OnboardingPage />} /></Routes>, { route: '/onboarding/1', auth: withVat(GROUP_VAT) })
      expect(await screen.findByRole('button', { name: 'Generate request' })).toBeEnabled()
      expect(screen.queryByTestId('vat-group-fix')).not.toBeInTheDocument()
    })
  })
})
