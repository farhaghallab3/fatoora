import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlarmClock, CircleCheck, PauseCircle, RefreshCw, Rocket, ShieldAlert } from 'lucide-react'
import * as services from '../api/services'
import type { DashboardBrief, InvoiceStatus, StatusCounts } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { SandboxVatBanner } from '../components/layout/SandboxVatBanner'
import { Button } from '../components/ui/Button'
import { Card, CardHeader, EmptyState, ErrorBanner, PageHeader, Skeleton } from '../components/ui/Card'
import { STATUS_STYLES } from '../components/ui/status-styles'
import { useToast } from '../components/ui/toast-context'
import { errorMessage, pick } from '../lib/errors'
import { formatDateTime, formatMoney, formatNumber, type Lang } from '../lib/format'

type Period = 'today' | 'last_7_days' | 'last_30_days'
const CARD_ORDER: InvoiceStatus[] = ['reported', 'cleared', 'submitting', 'signed', 'rejected', 'error']

function BriefRow({ item, lang }: { item: DashboardBrief; lang: Lang }) {
  const reason = pick(item.error, lang) || pick(item.last_error, lang)
  return (
    <li>
      <Link to={`/invoices/${item.uuid}`} className="flex items-start justify-between gap-3 px-5 py-3 hover:bg-slate-50">
        <div className="min-w-0">
          <p className="ltr text-start text-sm font-semibold text-slate-900">{item.invoice_number}</p>
          {reason && <p className="mt-0.5 line-clamp-2 text-xs text-slate-500">{reason}</p>}
        </div>
        <div className="shrink-0 text-end">
          <p className="num text-sm font-medium text-slate-800">{formatMoney(item.payable_amount, lang)}</p>
          <p className="num text-xs text-slate-500">{formatDateTime(item.updated_at, lang)}</p>
        </div>
      </Link>
    </li>
  )
}

function AttentionCard({ title, help, items, count, lang, status }: { title: string; help: string; items: DashboardBrief[]; count: number; lang: Lang; status: InvoiceStatus }) {
  const { t } = useTranslation()
  return (
    <Card>
      <CardHeader
        title={
          <span className="flex items-center gap-2">
            <span className={`size-2.5 rounded-full ${STATUS_STYLES[status].dot}`} />
            {title}
            <span className="num rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700">{formatNumber(count, lang, 0)}</span>
          </span>
        }
        description={help}
      />
      {items.length === 0 ? (
        <EmptyState icon={<CircleCheck className="size-6" />} title={t('dashboard.attention.none')} />
      ) : (
        <>
          <ul className="divide-y divide-slate-100">{items.map((item) => <BriefRow key={item.uuid} item={item} lang={lang} />)}</ul>
          <div className="flex items-center justify-between border-t border-slate-100 px-5 py-3 text-sm">
            <span className="text-slate-500">{count > items.length ? t('dashboard.attention.more', { count: count - items.length }) : ''}</span>
            <Link to={`/invoices?status=${status}`} className="font-medium text-accent-700 hover:underline">{t('dashboard.attention.viewAll')}</Link>
          </div>
        </>
      )}
    </Card>
  )
}

export default function DashboardPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { canWrite } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [period, setPeriod] = useState<Period>('today')
  const stats = useQuery({ queryKey: ['stats'], queryFn: services.getDashboardStats, refetchInterval: 30_000 })

  const resume = useMutation({
    mutationFn: (id: number) => services.resumeQueue(id),
    onSuccess: () => {
      toast.push(t('dashboard.paused.resumed'), 'success')
      void queryClient.invalidateQueries({ queryKey: ['stats'] })
    },
    onError: (err) => toast.push(errorMessage(err, lang, t('common.errors.unknown')), 'error'),
  })

  if (stats.isError) return <ErrorBanner>{t('dashboard.loadFailed')} <button className="font-semibold underline" onClick={() => void stats.refetch()}>{t('common.actions.retry')}</button></ErrorBanner>

  const data = stats.data
  const counts: StatusCounts | undefined = data?.counts[period]

  return (
    <>
      <PageHeader
        title={t('dashboard.title')}
        description={t('dashboard.welcome')}
        actions={
          <>
            {data && <span className="num text-xs text-slate-500">{t('dashboard.updated', { time: formatDateTime(data.generated_at, lang) })}</span>}
            <Button variant="secondary" size="sm" icon={<RefreshCw className={`size-4 ${stats.isFetching ? 'animate-spin' : ''}`} />} onClick={() => void stats.refetch()}>{t('common.actions.refresh')}</Button>
          </>
        }
      />

      <div className="space-y-4">
        <SandboxVatBanner />
        {data && data.egs_units.onboarded === 0 && (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-accent-200 bg-accent-50 p-5">
            <div className="flex gap-3">
              <Rocket className="mt-0.5 size-6 shrink-0 text-accent-700" />
              <div>
                <p className="font-semibold text-accent-900">{t('dashboard.noUnit.title')}</p>
                <p className="mt-1 text-sm text-accent-800">{t('dashboard.noUnit.body')}</p>
              </div>
            </div>
            <Link to="/onboarding" className="inline-flex h-10 items-center rounded-lg bg-accent-700 px-4 text-sm font-medium text-white hover:bg-accent-800">{t('dashboard.noUnit.cta')}</Link>
          </div>
        )}

        {data && data.reporting_deadline.count > 0 && (
          <div role="alert" className="rounded-xl border border-amber-300 bg-amber-50 p-5">
            <div className="flex gap-3">
              <AlarmClock className="mt-0.5 size-6 shrink-0 text-amber-700" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold text-amber-900">{t('dashboard.deadline.title')} <span className="num">({formatNumber(data.reporting_deadline.count, lang, 0)})</span></p>
                <p className="mt-1 text-sm text-amber-900">{t('dashboard.deadline.body', { limit: data.reporting_deadline.limit_hours, threshold: data.reporting_deadline.threshold_hours })}</p>
                <ul className="mt-3 space-y-1 text-sm">
                  {data.reporting_deadline.invoices.map((i) => (
                    <li key={i.uuid} className="flex items-center justify-between gap-3">
                      <Link to={`/invoices/${i.uuid}`} className="ltr font-medium text-amber-950 underline">{i.invoice_number}</Link>
                      <span className="num text-xs text-amber-800">{t('dashboard.deadline.hours', { hours: formatNumber(i.hours_since_signed, lang, 1) })}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        )}

        {data?.paused_queues.map((queue) => (
          <div key={queue.egs_unit_id} role="alert" className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-orange-300 bg-orange-50 p-5">
            <div className="flex gap-3">
              <PauseCircle className="mt-0.5 size-6 shrink-0 text-orange-700" />
              <div>
                <p className="font-semibold text-orange-900">{t('dashboard.paused.title')}</p>
                <p className="mt-1 text-sm text-orange-900">{t('dashboard.paused.body', { name: queue.name })}</p>
                {queue.reason && <p className="ltr mt-1 text-start text-xs text-orange-800">{queue.reason}</p>}
              </div>
            </div>
            {canWrite && <Button variant="secondary" loading={resume.isPending} onClick={() => resume.mutate(queue.egs_unit_id)}>{t('dashboard.paused.resume')}</Button>}
          </div>
        ))}

        {data && data.certificates.length > 0 && (
          <div className="rounded-xl border border-red-200 bg-red-50 p-5">
            <div className="flex gap-3">
              <ShieldAlert className="mt-0.5 size-6 shrink-0 text-red-700" />
              <div className="flex-1">
                <p className="font-semibold text-red-900">{t('dashboard.certificates.title')}</p>
                <p className="mt-1 text-sm text-red-800">{t('dashboard.certificates.body')}</p>
                <ul className="mt-2 space-y-1 text-sm">
                  {data.certificates.map((c) => (
                    <li key={c.egs_unit_id} className="flex flex-wrap items-center gap-x-3">
                      <span className="font-medium text-red-950">{c.name}</span>
                      <span className="num text-red-800">{c.state === 'expired' ? t('dashboard.certificates.expired') : t('dashboard.certificates.expiring', { days: c.days_left })} ({formatDateTime(c.expires_at, lang)})</span>
                    </li>
                  ))}
                </ul>
              </div>
              <Link to="/units" className="self-center text-sm font-medium text-red-900 underline">{t('dashboard.certificates.manage')}</Link>
            </div>
          </div>
        )}
      </div>

      <div className="mt-6" role="tablist" aria-label={t('dashboard.title')}>
        <div className="inline-flex rounded-lg border border-slate-200 bg-white p-1">
          {(['today', 'last_7_days', 'last_30_days'] as Period[]).map((p) => (
            <button
              key={p}
              role="tab"
              aria-selected={period === p}
              onClick={() => setPeriod(p)}
              className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${period === p ? 'bg-accent-700 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-100'}`}
            >
              {t(`dashboard.periods.${p}`)}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7">
        {!counts
          ? Array.from({ length: 7 }, (_, i) => <Skeleton key={i} className="h-24" />)
          : (
            <>
              <Link to="/invoices" data-testid="count-total" className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-accent-300">
                <p className="text-xs font-medium text-slate-500">{t('dashboard.total')}</p>
                <p className="num mt-2 text-3xl font-bold text-slate-900">{formatNumber(counts.total, lang, 0)}</p>
              </Link>
              {CARD_ORDER.map((status) => (
                <Link key={status} to={`/invoices?status=${status}`} data-testid={`count-${status}`} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-accent-300">
                  <p className="flex items-center gap-2 text-xs font-medium text-slate-500">
                    <span className={`size-2 rounded-full ${STATUS_STYLES[status].dot}`} />
                    {t(`common.status.${status}`)}
                  </p>
                  <p className="num mt-2 text-3xl font-bold text-slate-900">{formatNumber(counts[status], lang, 0)}</p>
                </Link>
              ))}
            </>
          )}
      </div>

      <h2 className="mb-3 mt-8 text-lg font-bold text-slate-900">{t('dashboard.attention.title')}</h2>
      {!data ? (
        <Skeleton className="h-48" />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <AttentionCard status="rejected" title={t('dashboard.attention.rejected')} help={t('dashboard.attention.rejectedHelp')} items={data.needs_attention.rejected} count={data.needs_attention.rejected_count} lang={lang} />
          <AttentionCard status="error" title={t('dashboard.attention.error')} help={t('dashboard.attention.errorHelp')} items={data.needs_attention.error} count={data.needs_attention.error_count} lang={lang} />
        </div>
      )}
    </>
  )
}
