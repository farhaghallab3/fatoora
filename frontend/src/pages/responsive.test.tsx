import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import type { InvoiceDetail, InvoiceListItem } from '../api/types'
import { makeAuth, renderApp, useLanguage } from '../test/utils'
import InvoiceDetailPage from './InvoiceDetailPage'
import InvoicesPage from './InvoicesPage'

vi.mock('../api/services')
import * as services from '../api/services'

// The layout itself is checked in a real browser by e2e/responsive_check.py (jsdom has no layout). These tests pin the markup
// that makes it work: a card list for phones next to the table, which sits in its own horizontal scroller.

const listItem = (n: number): InvoiceListItem => ({
  uuid: `u-${n}`, external_id: `EXT-${n}`, invoice_number: `INV-${n}`, invoice_type: 'simplified', document_type: 'invoice', issue_date: '2026-11-02', issue_time: '14:30:00',
  currency: 'SAR', payable_amount: '46.00', tax_amount: '6.00', status: 'reported', created_at: '2026-11-02T11:30:00Z', updated_at: '2026-11-02T11:31:00Z',
})

const detail = {
  ...listItem(1), buyer: null, line_extension_amount: '40.00', allowance_total: '0.00', tax_exclusive_amount: '40.00', tax_inclusive_amount: '46.00', icv: 1, invoice_hash: 'H=',
  qr_code: '', cleared_qr_code: '', signed_at: null, submit_requested_at: null, submit_disabled: false, submitted_at: null, zatca_status: '', zatca_warnings: [], zatca_errors: [],
  accepted_as_duplicate: false, attempts: 0, next_retry_at: null, last_error: null, links: { self: 'x', xml: null, cleared_xml: null }, submissions: [],
  lines: [
    { line_number: 1, name: 'Coffee beans with a very long descriptive product name', quantity: '2', unit_price: '10.00', discount: '5.00', tax_category: 'S', tax_percent: '15.00', line_extension_amount: '20.00', tax_amount: '3.00', rounding_amount: '23.00' },
    { line_number: 2, name: 'Cake', quantity: '1', unit_price: '20.00', discount: '0.00', tax_category: 'S', tax_percent: '15.00', line_extension_amount: '20.00', tax_amount: '3.00', rounding_amount: '23.00' },
  ],
} as InvoiceDetail

beforeEach(async () => {
  vi.resetAllMocks()
  await useLanguage('en')
})

describe('mobile layout markup', () => {
  it('invoice lines: one card per line (phones) next to a table that scrolls inside itself (sm and up)', async () => {
    vi.mocked(services.getInvoice).mockResolvedValue(detail)
    renderApp(<Routes><Route path="/invoices/:uuid" element={<InvoiceDetailPage />} /></Routes>, { route: '/invoices/u-1', auth: makeAuth() })
    const cards = await screen.findByTestId('lines-cards')
    expect(cards).toHaveClass('sm:hidden')
    const items = within(cards).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Coffee beans with a very long descriptive product name')
    expect(items[0]).toHaveTextContent('2 × SAR 10.00') // quantity × price
    expect(items[0]).toHaveTextContent('15%')            // VAT
    expect(items[0]).toHaveTextContent('SAR 23.00')      // total
    const table = screen.getByRole('table', { hidden: true })
    expect(table.parentElement).toHaveClass('overflow-x-auto', 'hidden', 'sm:block')
  })

  it('invoices list: one card per invoice linking to its detail page, and the table in its own scroller', async () => {
    vi.mocked(services.listInvoices).mockResolvedValue({ count: 2, next: null, previous: null, results: [listItem(1), listItem(2)] })
    renderApp(<InvoicesPage />)
    const cards = await screen.findByTestId('invoice-cards')
    expect(cards).toHaveClass('sm:hidden')
    const links = await within(cards).findAllByRole('link')
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['/invoices/u-1', '/invoices/u-2'])
    expect(links[0]).toHaveTextContent('INV-1')
    expect(links[0]).toHaveTextContent('SAR 46.00')
    expect(screen.getByRole('table', { hidden: true }).parentElement).toHaveClass('overflow-x-auto')
  })
})
