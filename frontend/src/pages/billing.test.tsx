import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Billing, Plan } from '../api/types'
import { UsageBanner } from '../components/layout/UsageBanner'
import { isPaid, usageLevel, whatsappDigits, whatsappLink } from '../lib/billing'
import { makeAuth, renderApp, useLanguage } from '../test/utils'
import BillingPage from './BillingPage'
import RegisterPage from './RegisterPage'

vi.mock('../api/services')
import * as services from '../api/services'

const plan = (code: string, ar: string, en: string, quota: number, price: string, extra: Partial<Plan> = {}): Plan => ({
  code, name_ar: ar, name_en: en, monthly_invoice_quota: quota, max_egs_units: 1, max_api_keys: 3, max_webhooks: 2, price_sar_monthly: price, price_sar_yearly: String(Number(price) * 10), ...extra,
})
const PLANS = [plan('sandbox', 'التجريبية', 'Sandbox', 200, '0'), plan('starter', 'الأساسية', 'Starter', 500, '99'), plan('business', 'الأعمال', 'Business', 3000, '249'), plan('pro', 'الاحترافية', 'Pro', 15000, '599')]

const billing = (signed: number, over: Partial<Billing> = {}): Billing => ({
  plan: PLANS[0], status: 'active', paid_active: false, current_period_start: null, period_end: null,
  usage: { period: '2026-11', signed, quota: 200, remaining: Math.max(0, 200 - signed), percent: Math.min(100, Math.floor((signed * 100) / 200)), resets_at: '2026-12-01T00:00:00+03:00' },
  limits: { egs_units: { used: 1, max: 2 }, api_keys: { used: 1, max: 3 }, webhooks: { used: 0, max: 2 } },
  plans: PLANS, sales_whatsapp_number: '+966 50 000 0000', ...over,
})

beforeEach(async () => {
  vi.resetAllMocks()
  await useLanguage('ar')
})

describe('billing helpers', () => {
  it('builds a wa.me link with digits only and an encoded message', () => {
    expect(whatsappDigits('+966 50-000 0000')).toBe('966500000000')
    const link = whatsappLink('+966 50-000 0000', 'مرحباً\nالرقم الضريبي: 300')!
    expect(link.startsWith('https://wa.me/966500000000?text=')).toBe(true)
    expect(decodeURIComponent(link.split('?text=')[1])).toBe('مرحباً\nالرقم الضريبي: 300')
    expect(whatsappLink('', 'x')).toBeNull()
  })
  it('classifies usage at the 80 % and 100 % points', () => {
    expect(usageLevel({ signed: 159, quota: 200 })).toBe('ok')
    expect(usageLevel({ signed: 160, quota: 200 })).toBe('warn')
    expect(usageLevel({ signed: 200, quota: 200 })).toBe('full')
    expect(isPaid(PLANS[0])).toBe(false)
    expect(isPaid(PLANS[1])).toBe(true)
  })
})

describe('billing page', () => {
  it('shows the usage bar, limits and the Arabic plans table with the current plan marked', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(50))
    renderApp(<BillingPage />)
    expect(await screen.findByRole('heading', { name: 'الباقة والاستخدام' })).toBeInTheDocument()
    const bar = await screen.findByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '25')
    const table = screen.getByRole('table')
    for (const name of ['التجريبية', 'الأساسية', 'الأعمال', 'الاحترافية']) expect(within(table).getByText(name)).toBeInTheDocument()
    expect(within(table).getByText('باقتك')).toBeInTheDocument()
    expect(within(table).getByText('مجاناً')).toBeInTheDocument()
    expect(screen.getAllByText('وحدات الفوترة')).toHaveLength(2) // limits card + table row
  })

  it('Upgrade opens WhatsApp with an Arabic message holding the organization name and VAT number', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(10))
    renderApp(<BillingPage />, { auth: makeAuth('owner') })
    const button = await screen.findByRole('link', { name: 'ترقية الباقة' })
    const href = button.getAttribute('href')!
    expect(href.startsWith('https://wa.me/966500000000?text=')).toBe(true)
    const text = decodeURIComponent(href.split('?text=')[1])
    expect(text).toContain('أكمي')
    expect(text).toContain('300000000000003')
    expect(text).toContain('فاتورة كونكت')
    expect(button).toHaveAttribute('target', '_blank')
  })

  it('stays Arabic in the WhatsApp message even when the dashboard is in English, and asks for a specific plan', async () => {
    await useLanguage('en')
    vi.mocked(services.getBilling).mockResolvedValue(billing(10))
    renderApp(<BillingPage />)
    const request = await screen.findAllByRole('link', { name: 'Request this plan' })
    expect(request).toHaveLength(3) // starter, business, pro: not the current free plan
    const text = decodeURIComponent(request[0].getAttribute('href')!.split('?text=')[1])
    expect(text).toContain('الباقة المطلوبة: الأساسية')
    expect(text).toContain('300000000000003')
  })

  it('without a sales number there is no link, only a hint', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(10, { sales_whatsapp_number: '' }))
    renderApp(<BillingPage />)
    expect(await screen.findByText('لم يُضبط رقم المبيعات بعد. تواصل مع الدعم.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'ترقية الباقة' })).not.toBeInTheDocument()
  })

  it('a production organization without an active paid plan is told it needs one', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(10))
    const auth = makeAuth('owner')
    auth.organization = { ...auth.organization!, environment: 'production' }
    renderApp(<BillingPage />, { auth })
    expect(await screen.findByText('بيئة الإنتاج تتطلب باقة مدفوعة فعّالة.')).toBeInTheDocument()
  })
})

describe('usage banner', () => {
  it('is hidden below 80 %', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(100))
    const { client } = renderApp(<UsageBanner />)
    await waitFor(() => expect(client.getQueryData(['billing'])).toBeDefined())
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
  it('warns at 80 % with the numbers and a link to the billing page', async () => {
    vi.mocked(services.getBilling).mockResolvedValue(billing(170))
    renderApp(<UsageBanner />)
    expect(await screen.findByRole('status')).toHaveTextContent('85%')
    expect(screen.getByRole('link', { name: 'الباقة والاستخدام' })).toHaveAttribute('href', '/billing')
  })
  it('at 100 % says new invoices cannot be signed but signed ones are still sent', async () => {
    await useLanguage('en')
    vi.mocked(services.getBilling).mockResolvedValue(billing(200))
    renderApp(<UsageBanner />)
    const banner = await screen.findByRole('status')
    expect(banner).toHaveTextContent('cannot be signed')
    expect(banner).toHaveTextContent('still sent to ZATCA')
  })
})

describe('registration', () => {
  it('does not offer the production environment (it needs a paid plan)', async () => {
    renderApp(<RegisterPage />)
    const select = await screen.findByLabelText('البيئة')
    expect(within(select).getAllByRole('option').map((o) => (o as HTMLOptionElement).value)).toEqual(['sandbox', 'simulation'])
  })
})
