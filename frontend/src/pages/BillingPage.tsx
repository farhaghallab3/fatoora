import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { MessageCircle } from 'lucide-react'
import * as services from '../api/services'
import type { Billing, Plan } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Card, CardHeader, ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { formatDate, formatMoney, formatNumber, type Lang } from '../lib/format'
import { isPaid, planName, usageLevel, whatsappLink } from '../lib/billing'

const BAR_TONE = { ok: 'bg-emerald-500', warn: 'bg-amber-500', full: 'bg-red-600' } as const

function UsageCard({ billing, lang }: { billing: Billing; lang: Lang }) {
  const { t } = useTranslation()
  const { usage } = billing
  const level = usageLevel(usage)
  return (
    <Card>
      <CardHeader title={t('billing.usage.title')} description={t('billing.usage.resets', { date: formatDate(usage.resets_at, lang) })} />
      <div className="space-y-3 px-5 py-5">
        <div className="flex items-baseline justify-between gap-3">
          <p className="num text-3xl font-bold text-slate-900">
            {formatNumber(usage.signed, lang, 0)}
            <span className="ms-2 text-base font-medium text-slate-500">{t('billing.usage.of', { quota: formatNumber(usage.quota, lang, 0) })}</span>
          </p>
          <p className="num text-sm font-semibold text-slate-700">{usage.percent}%</p>
        </div>
        <div
          role="progressbar"
          aria-label={t('billing.usage.aria')}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={usage.percent}
          className="h-3 overflow-hidden rounded-full bg-slate-100"
        >
          <div className={`h-full rounded-full transition-all ${BAR_TONE[level]}`} style={{ width: `${usage.percent}%` }} />
        </div>
        <p className="text-sm text-slate-500">{t('billing.usage.remaining', { count: usage.remaining })}</p>
      </div>
    </Card>
  )
}

function LimitsCard({ billing, lang }: { billing: Billing; lang: Lang }) {
  const { t } = useTranslation()
  return (
    <Card>
      <CardHeader title={t('billing.limits.title')} />
      <dl className="divide-y divide-slate-100">
        {(Object.keys(billing.limits) as (keyof Billing['limits'])[]).map((key) => {
          const { used, max } = billing.limits[key]
          return (
            <div key={key} className="flex items-center justify-between px-5 py-3 text-sm">
              <dt className="text-slate-600">{t(`billing.limits.${key}`)}</dt>
              <dd className={`num font-semibold ${used >= max ? 'text-red-700' : 'text-slate-900'}`}>
                {formatNumber(used, lang, 0)} / {formatNumber(max, lang, 0)}
              </dd>
            </div>
          )
        })}
      </dl>
    </Card>
  )
}

function PlansTable({ billing, lang, requestHref }: { billing: Billing; lang: Lang; requestHref: (plan: Plan) => string | null }) {
  const { t } = useTranslation()
  const rows: { label: string; cell: (p: Plan) => string }[] = [
    { label: t('billing.plans.quota'), cell: (p) => formatNumber(p.monthly_invoice_quota, lang, 0) },
    { label: t('billing.plans.units'), cell: (p) => formatNumber(p.max_egs_units, lang, 0) },
    { label: t('billing.plans.keys'), cell: (p) => formatNumber(p.max_api_keys, lang, 0) },
    { label: t('billing.plans.hooks'), cell: (p) => formatNumber(p.max_webhooks, lang, 0) },
    { label: t('billing.plans.env'), cell: (p) => (isPaid(p) ? t('billing.plans.envAll') : t('billing.plans.envSandbox')) },
    { label: t('billing.plans.price'), cell: (p) => (isPaid(p) ? `${formatMoney(p.price_sar_monthly, lang)} ${t('billing.plans.sar')}` : t('billing.plans.free')) },
    { label: t('billing.plans.priceYearly'), cell: (p) => (isPaid(p) ? `${formatMoney(p.price_sar_yearly, lang)} ${t('billing.plans.sar')}` : '-') },
  ]
  return (
    <Card>
      <CardHeader title={t('billing.plans.title')} />
      <div className="overflow-x-auto">
        <table className="w-full min-w-[40rem] text-sm">
          <thead>
            <tr className="border-b border-slate-100 text-start">
              <th scope="col" className="px-4 py-3 text-start font-medium text-slate-500">{t('billing.plans.name')}</th>
              {billing.plans.map((plan) => {
                const current = plan.code === billing.plan.code
                return (
                  <th key={plan.code} scope="col" className={`px-4 py-3 text-start ${current ? 'bg-accent-50' : ''}`}>
                    <span className="block text-base font-bold text-slate-900">{planName(plan, lang)}</span>
                    {current && <span className="mt-1 inline-block rounded-md bg-accent-700 px-2 py-0.5 text-xs font-medium text-white">{t('billing.plans.yourPlan')}</span>}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((row) => (
              <tr key={row.label}>
                <th scope="row" className="px-4 py-3 text-start font-medium text-slate-600">{row.label}</th>
                {billing.plans.map((plan) => (
                  <td key={plan.code} className={`num px-4 py-3 ${plan.code === billing.plan.code ? 'bg-accent-50 font-semibold' : ''}`}>{row.cell(plan)}</td>
                ))}
              </tr>
            ))}
            <tr>
              <td className="px-4 py-3" />
              {billing.plans.map((plan) => {
                const href = isPaid(plan) && plan.code !== billing.plan.code ? requestHref(plan) : null
                return (
                  <td key={plan.code} className={`px-4 py-3 ${plan.code === billing.plan.code ? 'bg-accent-50' : ''}`}>
                    {href && (
                      <a href={href} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-accent-700 underline">
                        {t('billing.plans.request')}
                      </a>
                    )}
                  </td>
                )
              })}
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  )
}

export default function BillingPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { organization } = useAuth()
  const query = useQuery({ queryKey: ['billing'], queryFn: services.getBilling })
  const billing = query.data

  // The sales message is always Arabic: the sales team reads it, whatever language the dashboard is in.
  const href = (plan?: Plan) => {
    if (!billing || !organization) return null
    const t_ar = i18n.getFixedT('ar')
    const message =
      t_ar('billing.upgrade.message', { name: organization.name_ar || organization.name, vat: organization.vat_number }) +
      (plan ? t_ar('billing.upgrade.messagePlan', { plan: plan.name_ar }) : '')
    return whatsappLink(billing.sales_whatsapp_number, message)
  }
  const upgrade = href()

  return (
    <div>
      <PageHeader
        title={t('billing.title')}
        description={t('billing.description')}
        actions={
          billing &&
          (upgrade ? (
            <a href={upgrade} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 rounded-lg bg-accent-700 px-4 py-2 text-sm font-semibold text-white hover:bg-accent-800">
              <MessageCircle className="size-4" />
              {t('billing.upgrade.button')}
            </a>
          ) : (
            <span className="text-sm text-slate-500">{t('billing.upgrade.noNumber')}</span>
          ))
        }
      />
      {query.isError && <ErrorBanner>{t('billing.loadError')}</ErrorBanner>}
      {query.isLoading && (
        <div className="space-y-4">
          <Skeleton className="h-40" />
          <Skeleton className="h-64" />
        </div>
      )}
      {billing && (
        <div className="space-y-6">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
              <div>
                <p className="text-xs text-slate-500">{t('billing.current.plan')}</p>
                <p className="text-xl font-bold text-slate-900">{planName(billing.plan, lang)}</p>
                <p className="mt-1 text-sm text-slate-500">
                  {isPaid(billing.plan)
                    ? billing.period_end
                      ? t('billing.current.renews', { date: formatDate(billing.period_end, lang) })
                      : t('billing.current.noPeriod')
                    : t('billing.current.free')}
                </p>
              </div>
              <span className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">{t(`billing.current.status.${billing.status}`)}</span>
            </div>
            {!billing.paid_active && organization?.environment === 'production' && (
              <Notice tone="warning" className="m-5 mt-0">{t('billing.current.needPaid')}</Notice>
            )}
          </Card>
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="lg:col-span-2"><UsageCard billing={billing} lang={lang} /></div>
            <LimitsCard billing={billing} lang={lang} />
          </div>
          <PlansTable billing={billing} lang={lang} requestHref={href} />
          <p className="text-sm text-slate-500">{t('billing.upgrade.hint')}</p>
        </div>
      )}
    </div>
  )
}
