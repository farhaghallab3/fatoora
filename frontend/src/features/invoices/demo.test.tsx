import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import type { EGSUnit, Environment, InvoiceDetail, InvoiceListItem, Role } from '../../api/types'
import InvoicesPage from '../../pages/InvoicesPage'
import { makeAuth, renderApp, useLanguage } from '../../test/utils'

vi.mock('../../api/services')
import * as services from '../../api/services'

const auth = (role: Role = 'owner', environment: Environment = 'sandbox', vat = '399999999900003') => {
  const state = makeAuth(role)
  state.organization = { ...state.organization!, environment, vat_number: vat }
  return state
}

const unit = (id: number, extra: Partial<EGSUnit> = {}): EGSUnit => ({
  id, name: `Unit ${id}`, common_name: '', vat_group_member_tin: '', serial_number: 's', invoice_types: 'both', onboarding_status: 'production_csid', onboarding_error: null,
  onboarded_at: '2026-11-01T00:00:00Z', certificate_expires_at: null, icv_counter: 0, has_private_key: true, has_compliance_csid: true, has_production_csid: true,
  credentials_need_attention: false, queue_paused_at: null, queue_pause_reason: '', is_active: true, created_at: '2026-11-01T00:00:00Z', ...extra,
})
const row = (n: number, extra: Partial<InvoiceListItem> = {}): InvoiceListItem => ({
  uuid: `u-${n}`, external_id: `E${n}`, invoice_number: `INV-${n}`, invoice_type: 'simplified', document_type: 'invoice', issue_date: '2026-11-02', issue_time: '14:30:00', currency: 'SAR',
  payable_amount: '46.00', tax_amount: '6.00', status: 'reported', created_at: '2026-11-02T11:30:00Z', updated_at: '2026-11-02T11:31:00Z', ...extra,
})

const open = (state = auth()) =>
  renderApp(
    <Routes>
      <Route path="/invoices" element={<InvoicesPage />} />
      <Route path="/invoices/:uuid" element={<p>detail page</p>} />
    </Routes>,
    { route: '/invoices', auth: state },
  )

beforeEach(async () => {
  vi.resetAllMocks()
  await useLanguage('en')
  vi.mocked(services.listInvoices).mockResolvedValue({ count: 1, next: null, previous: null, results: [row(1)] })
  vi.mocked(services.listUnits).mockResolvedValue([unit(1)])
})

const button = () => screen.queryByRole('button', { name: 'Send test invoice' })

describe('Send test invoice: who sees the button', () => {
  it.each([
    ['owner', 'sandbox', true],
    ['admin', 'simulation', true],
    ['owner', 'production', false],
    ['admin', 'production', false],
    ['viewer', 'sandbox', false],
    ['viewer', 'simulation', false],
  ] as [Role, Environment, boolean][])('%s in %s -> %s', async (role, environment, visible) => {
    open(auth(role, environment))
    await screen.findAllByText('INV-1')
    expect(button() !== null).toBe(visible)
  })
})

describe('Send test invoice: the modal', () => {
  it('preselects the only onboarded unit and prefills two Arabic items', async () => {
    vi.mocked(services.listUnits).mockResolvedValue([unit(1), unit(2, { onboarding_status: 'csr_generated', has_production_csid: false })])
    open()
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Send test invoice' }))
    const select = await screen.findByLabelText('EGS unit')
    await waitFor(() => expect(select).toHaveValue('1'))
    expect(within(select).queryByRole('option', { name: 'Unit 2' })).not.toBeInTheDocument() // not onboarded
    const lines = screen.getAllByTestId('demo-line')
    expect(lines).toHaveLength(2)
    expect(within(lines[0]).getByLabelText('Item name')).toHaveValue('قهوة عربية')
    expect(within(lines[1]).getByLabelText('Item name')).toHaveValue('تمر')
    expect(screen.queryByTestId('demo-buyer')).not.toBeInTheDocument() // simplified: no buyer
  })

  it('with several onboarded units the user chooses (nothing preselected)', async () => {
    vi.mocked(services.listUnits).mockResolvedValue([unit(1), unit(2)])
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    const select = await screen.findByLabelText('EGS unit')
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3))
    expect(select).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByText('Choose an EGS unit', { selector: 'p' })).toBeInTheDocument()
    expect(services.sendDemoInvoice).not.toHaveBeenCalled()
  })

  it('simplified: sends the form and opens the invoice page', async () => {
    vi.mocked(services.sendDemoInvoice).mockResolvedValue({ uuid: 'u-9', status: 'signed', is_demo: true } as InvoiceDetail)
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await waitFor(() => expect(screen.getByLabelText('EGS unit')).toHaveValue('1'))
    await user.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(services.sendDemoInvoice).toHaveBeenCalledWith({
      invoice_type: 'simplified', egs_unit_id: 1,
      lines: [
        { name: 'قهوة عربية', quantity: '2', unit_price: '25.00', tax_category: 'S' },
        { name: 'تمر', quantity: '1', unit_price: '40.00', tax_category: 'S' },
      ],
    }))
    expect(await screen.findByText('detail page')).toBeInTheDocument() // navigated to /invoices/u-9
  })

  it('standard: a valid sample buyer is prefilled (a different VAT than the seller) and is sent', async () => {
    vi.mocked(services.sendDemoInvoice).mockResolvedValue({ uuid: 'u-10', status: 'signed', is_demo: true } as InvoiceDetail)
    open(auth('owner', 'sandbox', '399999999900003'))
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await user.selectOptions(await screen.findByLabelText('Invoice type'), 'standard')
    const buyer = await screen.findByTestId('demo-buyer')
    expect(within(buyer).getByLabelText('Buyer VAT number')).toHaveValue('300000000000003')
    expect(within(buyer).getByLabelText('Postal code')).toHaveValue('12345')
    await waitFor(() => expect(screen.getByLabelText('EGS unit')).toHaveValue('1'))
    await user.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(services.sendDemoInvoice).toHaveBeenCalled())
    const sent = vi.mocked(services.sendDemoInvoice).mock.calls[0][0]
    expect(sent.invoice_type).toBe('standard')
    expect(sent.buyer).toMatchObject({ vat_number: '300000000000003', building_number: '1234', additional_number: '5678', city: 'الرياض', province: 'منطقة الرياض', country_code: 'SA' })
  })

  it('standard with a seller that already has the sample VAT: the buyer gets another one', async () => {
    open(auth('owner', 'simulation', '300000000000003'))
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await user.selectOptions(await screen.findByLabelText('Invoice type'), 'standard')
    expect(within(await screen.findByTestId('demo-buyer')).getByLabelText('Buyer VAT number')).toHaveValue('311111111100003')
  })

  it('refuses bad input before calling the server', async () => {
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await waitFor(() => expect(screen.getByLabelText('EGS unit')).toHaveValue('1'))
    const [first] = screen.getAllByTestId('demo-line')
    await user.clear(within(first).getByLabelText('Item name'))
    await user.clear(within(first).getByLabelText('Quantity'))
    await user.type(within(first).getByLabelText('Quantity'), '0')
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByText('This field is required')).toBeInTheDocument()
    expect(screen.getByText('The quantity must be greater than zero')).toBeInTheDocument()
    expect(services.sendDemoInvoice).not.toHaveBeenCalled()
  })

  it('lines can be added and removed (at least one stays)', async () => {
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await user.click(await screen.findByRole('button', { name: 'Add a line' }))
    expect(screen.getAllByTestId('demo-line')).toHaveLength(3)
    for (const remove of screen.getAllByRole('button', { name: 'Remove the line' }).slice(0, 2)) await user.click(remove)
    expect(screen.getAllByTestId('demo-line')).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Remove the line' })).toBeDisabled()
  })

  it('without an onboarded unit: a hint with a link, and sending is disabled', async () => {
    vi.mocked(services.listUnits).mockResolvedValue([unit(1, { onboarding_status: 'csr_generated', has_production_csid: false })])
    open()
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Send test invoice' }))
    expect(await screen.findByText(/no onboarded EGS unit/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ZATCA onboarding' })).toHaveAttribute('href', '/onboarding')
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
  })

  it('shows the server error and stays open', async () => {
    const { AxiosError } = await import('axios')
    vi.mocked(services.sendDemoInvoice).mockRejectedValue(new AxiosError('x', 'ERR_BAD_REQUEST', undefined, {}, {
      status: 403, statusText: '', headers: {}, config: {} as never,
      data: { code: 'demo_not_available', message_en: 'Test invoices can only be sent in sandbox and simulation.', message_ar: 'x' },
    }))
    open()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Send test invoice' }))
    await waitFor(() => expect(screen.getByLabelText('EGS unit')).toHaveValue('1'))
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Test invoices can only be sent')
    expect(screen.queryByText('detail page')).not.toBeInTheDocument()
  })
})

describe('Demo badge in the list', () => {
  it('marks demo invoices only (table and phone cards)', async () => {
    await useLanguage('ar')
    vi.mocked(services.listInvoices).mockResolvedValue({ count: 2, next: null, previous: null, results: [row(1, { is_demo: true }), row(2, { is_demo: false })] })
    open()
    await screen.findAllByText('INV-1')
    const badges = screen.getAllByTestId('demo-badge')
    expect(badges).toHaveLength(2) // the table row + the phone card of INV-1, nothing for INV-2
    expect(badges[0]).toHaveTextContent('تجريبية')
  })
})
