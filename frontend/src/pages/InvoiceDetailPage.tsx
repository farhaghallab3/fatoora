import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, ArrowRight, Check, Download, RotateCcw, Send, X } from 'lucide-react'
import * as services from '../api/services'
import type { InvoiceDetail, InvoiceStatus, ZatcaMessage } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { Card, CardHeader, EmptyState, ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { QrImage } from '../components/ui/QrImage'
import { StatusBadge } from '../components/ui/StatusBadge'
import { STATUS_STYLES } from '../components/ui/status-styles'
import { useToast } from '../components/ui/toast-context'
import { errorMessage, errorStatus, pick } from '../lib/errors'
import { formatDate, formatDateTime, formatMoney, formatNumber, type Lang } from '../lib/format'

const FINAL: InvoiceStatus[] = ['cleared', 'reported', 'rejected', 'error']

function Timeline({ invoice, lang }: { invoice: InvoiceDetail; lang: Lang }) {
  const { t } = useTranslation()
  const final = FINAL.includes(invoice.status)
  const inFlight = invoice.status === 'submitting' || final || invoice.attempts > 0
  const signed = Boolean(invoice.signed_at) || ['signed', 'submitting', 'cleared', 'reported', 'rejected', 'error'].includes(invoice.status)
  const steps = [
    { id: 'validated', reached: true, at: invoice.created_at, tone: 'bg-emerald-500' },
    { id: 'signed', reached: signed, at: invoice.signed_at, tone: 'bg-emerald-500' },
    { id: 'submitting', reached: inFlight, at: invoice.submit_requested_at, tone: invoice.status === 'submitting' ? 'bg-blue-500' : 'bg-emerald-500' },
    { id: 'final', reached: final, at: invoice.submitted_at ?? (final ? invoice.updated_at : null), tone: STATUS_STYLES[invoice.status].dot },
  ]
  return (
    <ol className="grid gap-4 sm:grid-cols-4" data-testid="timeline">
      {steps.map((step, index) => {
        const active = invoice.status === 'submitting' && step.id === 'submitting'
        return (
          <li key={step.id} data-step={step.id} data-reached={step.reached} className="relative flex gap-3 sm:flex-col">
            <div className="flex items-center gap-2 sm:w-full">
              <span className={`flex size-7 shrink-0 items-center justify-center rounded-full text-white ${step.reached ? step.tone : 'bg-slate-200'} ${active ? 'animate-pulse' : ''}`}>
                {step.id === 'final' && (invoice.status === 'rejected' || invoice.status === 'error') ? <X className="size-4" /> : step.reached ? <Check className="size-4" /> : <span className="num text-xs text-slate-500">{index + 1}</span>}
              </span>
              {index < steps.length - 1 && <span className={`hidden h-0.5 flex-1 rounded sm:block ${steps[index + 1].reached ? 'bg-emerald-300' : 'bg-slate-200'}`} />}
            </div>
            <div>
              <p className={`text-sm font-semibold ${step.reached ? 'text-slate-900' : 'text-slate-400'}`}>
                {step.id === 'final' ? (final ? t(`common.status.${invoice.status}`) : t('invoices.detail.timelineSteps.final')) : t(`invoices.detail.timelineSteps.${step.id}`)}
              </p>
              <p className="num text-xs text-slate-500">
                {step.reached ? formatDateTime(step.at, lang) : step.id === 'final' ? t('invoices.detail.pendingFinal') : ''}
              </p>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function Messages({ items, tone, lang }: { items: ZatcaMessage[]; tone: 'error' | 'warning'; lang: Lang }) {
  if (!items.length) return null
  const cls = tone === 'error' ? 'border-red-200 bg-red-50 text-red-900' : 'border-amber-200 bg-amber-50 text-amber-900'
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={`${item.code}-${index}`} className={`rounded-lg border p-3 text-sm ${cls}`}>
          <p className="ltr text-start text-xs font-semibold opacity-80">{item.code}</p>
          <p className="mt-0.5">{pick(item, lang)}</p>
          {lang === 'ar' && item.message_en && <p className="ltr mt-1 text-start text-xs opacity-70">{item.message_en}</p>}
        </li>
      ))}
    </ul>
  )
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-sm font-medium text-slate-900">{children}</dd>
    </div>
  )
}

export default function InvoiceDetailPage() {
  const { uuid = '' } = useParams()
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const rtl = i18n.dir() === 'rtl'
  const Back = rtl ? ArrowRight : ArrowLeft
  const { canWrite } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [downloading, setDownloading] = useState<string | null>(null)

  const query = useQuery({
    queryKey: ['invoice', uuid],
    queryFn: () => services.getInvoice(uuid),
    refetchInterval: (q) => (q.state.data && ['signed', 'submitting'].includes(q.state.data.status) && !q.state.data.submit_disabled ? 4000 : false),
  })

  const done = (message: string) => {
    toast.push(message, 'success')
    void queryClient.invalidateQueries({ queryKey: ['invoice', uuid] })
    void queryClient.invalidateQueries({ queryKey: ['stats'] })
  }
  const retry = useMutation({ mutationFn: () => services.retryInvoice(uuid), onSuccess: () => done(t('invoices.detail.actions.retried')), onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error') })
  const submit = useMutation({ mutationFn: () => services.submitInvoice(uuid), onSuccess: () => done(t('invoices.detail.actions.submitted')), onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error') })

  const download = async (kind: 'xml' | 'cleared-xml') => {
    setDownloading(kind)
    try {
      await services.downloadXml(uuid, kind, `${query.data?.invoice_number ?? uuid}${kind === 'xml' ? '' : '-cleared'}.xml`)
    } catch {
      toast.push(t('invoices.detail.actions.downloadFailed'), 'error')
    } finally {
      setDownloading(null)
    }
  }

  if (query.isError) {
    return errorStatus(query.error) === 404 ? <EmptyState title={t('invoices.detail.notFound')} action={<Link to="/invoices" className="text-sm font-medium text-accent-700 underline">{t('invoices.detail.back')}</Link>} /> : <ErrorBanner>{t('invoices.loadFailed')}</ErrorBanner>
  }
  const invoice = query.data
  if (!invoice) return <div className="space-y-4"><Skeleton className="h-10 w-72" /><Skeleton className="h-32" /><Skeleton className="h-64" /></div>

  const canSubmit = canWrite && (invoice.status === 'validated' || (invoice.status === 'signed' && invoice.submit_disabled))
  const canRetry = canWrite && invoice.status === 'error'

  return (
    <>
      <Link to="/invoices" className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-accent-700">
        <Back className="size-4" />
        {t('invoices.detail.back')}
      </Link>
      <PageHeader
        title={<span className="ltr inline-flex items-center gap-3">{invoice.invoice_number}<StatusBadge status={invoice.status} /></span>}
        description={`${t(`common.docType.${invoice.document_type}`)} · ${t(`common.type.${invoice.invoice_type}`)}`}
        actions={
          <>
            {canRetry && <Button icon={<RotateCcw className="size-4" />} loading={retry.isPending} onClick={() => retry.mutate()}>{t('invoices.detail.actions.retry')}</Button>}
            {canSubmit && <Button icon={<Send className="size-4" />} loading={submit.isPending} onClick={() => submit.mutate()}>{t('invoices.detail.actions.submit')}</Button>}
          </>
        }
      />

      <div className="space-y-4">
        {canRetry && <Notice tone="warning">{t('invoices.detail.actions.retryHelp')}</Notice>}
        {invoice.submit_disabled && invoice.status === 'signed' && <Notice tone="info">{t('invoices.detail.submitDisabled')}</Notice>}
        {invoice.accepted_as_duplicate && <Notice tone="info">{t('invoices.detail.duplicate')}</Notice>}
        {invoice.last_error && ['submitting', 'error', 'signed'].includes(invoice.status) && (
          <ErrorBanner><span className="font-semibold">{t('invoices.detail.lastError')}: </span>{pick(invoice.last_error, lang)}</ErrorBanner>
        )}

        <Card className="p-5">
          <h2 className="mb-4 text-base font-semibold text-slate-900">{t('invoices.detail.timeline')}</h2>
          <Timeline invoice={invoice} lang={lang} />
        </Card>

        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <Card>
              <CardHeader title={t('invoices.detail.lines')} />
              {/* Phones (< 640px): one card per line. From sm up: the table, inside its own horizontal scroller. */}
              <ul className="divide-y divide-slate-100 sm:hidden" data-testid="lines-cards">
                {invoice.lines.map((line) => (
                  <li key={line.line_number} className="space-y-2 px-4 py-3.5">
                    <p className="break-words font-medium text-slate-900">{line.name}</p>
                    {Number(line.discount) > 0 && <p className="text-xs text-slate-400">{t('invoices.detail.line.discount')}: {formatMoney(line.discount, lang)}</p>}
                    <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
                      <div><dt className="text-xs text-slate-500">{t('invoices.detail.line.qty')} × {t('invoices.detail.line.price')}</dt><dd className="num"><bdi>{formatNumber(line.quantity, lang, 4)} × {formatMoney(line.unit_price, lang)}</bdi></dd></div>
                      <div><dt className="text-xs text-slate-500">{t('invoices.detail.line.tax')}</dt><dd className="num"><bdi>{formatNumber(line.tax_percent, lang, 0)}% · {formatMoney(line.tax_amount, lang)}</bdi></dd></div>
                      <div className="col-span-2 flex items-baseline justify-between gap-3 border-t border-slate-100 pt-1.5"><dt className="text-xs text-slate-500">{t('invoices.detail.line.total')}</dt><dd className="num font-semibold text-slate-900">{formatMoney(line.rounding_amount, lang)}</dd></div>
                    </dl>
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-x-auto sm:block">
                <table className="w-full min-w-[34rem] text-sm">
                  <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5 text-start">{t('invoices.detail.line.name')}</th>
                      <th className="px-4 py-2.5 text-end">{t('invoices.detail.line.qty')}</th>
                      <th className="px-4 py-2.5 text-end">{t('invoices.detail.line.price')}</th>
                      <th className="px-4 py-2.5 text-end">{t('invoices.detail.line.tax')}</th>
                      <th className="px-4 py-2.5 text-end">{t('invoices.detail.line.total')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {invoice.lines.map((line) => (
                      <tr key={line.line_number}>
                        <td className="px-4 py-3">{line.name}{Number(line.discount) > 0 && <span className="block text-xs text-slate-400">{t('invoices.detail.line.discount')}: {formatMoney(line.discount, lang)}</span>}</td>
                        <td className="num px-4 py-3 text-end">{formatNumber(line.quantity, lang, 4)}</td>
                        <td className="num px-4 py-3 text-end">{formatMoney(line.unit_price, lang)}</td>
                        <td className="num px-4 py-3 text-end">{formatNumber(line.tax_percent, lang, 0)}%<span className="block text-xs text-slate-400">{formatMoney(line.tax_amount, lang)}</span></td>
                        <td className="num px-4 py-3 text-end font-medium">{formatMoney(line.rounding_amount, lang)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <dl className="ms-auto w-full max-w-sm space-y-1.5 border-t border-slate-100 px-5 py-4 text-sm">
                {([
                  ['net', invoice.line_extension_amount],
                  ...(Number(invoice.allowance_total) > 0 ? [['allowance', invoice.allowance_total]] : []),
                  ['exclusive', invoice.tax_exclusive_amount],
                  ['tax', invoice.tax_amount],
                  ['inclusive', invoice.tax_inclusive_amount],
                ] as [string, string][]).map(([key, value]) => (
                  <div key={key} className="flex justify-between gap-4"><dt className="text-slate-500">{t(`invoices.detail.totals.${key}`)}</dt><dd className="num">{formatMoney(value, lang)}</dd></div>
                ))}
                <div className="flex justify-between gap-4 border-t border-slate-200 pt-2 text-base font-bold"><dt>{t('invoices.detail.totals.payable')}</dt><dd className="num">{formatMoney(invoice.payable_amount, lang)}</dd></div>
              </dl>
            </Card>

            <Card>
              <CardHeader title={t('invoices.detail.zatca')} />
              <div className="space-y-4 p-5">
                {invoice.zatca_errors.length === 0 && invoice.zatca_warnings.length === 0 && <p className="text-sm text-slate-500">{t('invoices.detail.noMessages')}</p>}
                {invoice.zatca_errors.length > 0 && <div><h3 className="mb-2 text-sm font-semibold text-red-700">{t('invoices.detail.errors')}</h3><Messages items={invoice.zatca_errors} tone="error" lang={lang} /></div>}
                {invoice.zatca_warnings.length > 0 && <div><h3 className="mb-2 text-sm font-semibold text-amber-700">{t('invoices.detail.warnings')}</h3><Messages items={invoice.zatca_warnings} tone="warning" lang={lang} /></div>}
              </div>
            </Card>

            {invoice.submissions.length > 0 && (
              <Card>
                <CardHeader title={t('invoices.detail.attemptsTable')} />
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[34rem] text-sm">
                    <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
                      <tr>
                        <th className="px-4 py-2.5 text-start">{t('invoices.detail.attempt.n')}</th>
                        <th className="px-4 py-2.5 text-start">{t('invoices.detail.attempt.endpoint')}</th>
                        <th className="px-4 py-2.5 text-start">{t('invoices.detail.attempt.outcome')}</th>
                        <th className="px-4 py-2.5 text-start">{t('invoices.detail.attempt.http')}</th>
                        <th className="px-4 py-2.5 text-start">{t('invoices.detail.attempt.time')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {invoice.submissions.map((s) => (
                        <tr key={s.attempt_number}>
                          <td className="num px-4 py-2.5">{s.attempt_number}</td>
                          <td className="px-4 py-2.5">{t(`invoices.detail.endpoints.${s.endpoint}`, { defaultValue: s.endpoint })}</td>
                          <td className="px-4 py-2.5">{t(`invoices.detail.outcomes.${s.outcome}`, { defaultValue: s.outcome })}{s.error_message && <span className="ltr block text-start text-xs text-slate-400">{s.error_message}</span>}</td>
                          <td className="num px-4 py-2.5">{s.response_status_code ?? '—'}</td>
                          <td className="num px-4 py-2.5 text-slate-500">{formatDateTime(s.created_at, lang)}{s.duration_ms !== null && ` · ${formatNumber(s.duration_ms, lang, 0)} ms`}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </div>

          <div className="space-y-4">
            <Card className="p-5">
              <dl className="space-y-3">
                <Fact label={t('invoices.detail.issued')}><span className="num">{formatDate(invoice.issue_date, lang)} {invoice.issue_time}</span></Fact>
                <Fact label={t('invoices.detail.external')}><span className="ltr block text-start">{invoice.external_id}</span></Fact>
                {invoice.buyer?.name && <Fact label={t('invoices.detail.buyer')}>{invoice.buyer.name}<span className="ltr block text-start text-xs font-normal text-slate-500">{invoice.buyer.vat_number}</span></Fact>}
                <Fact label={t('invoices.detail.icv')}><span className="num">{invoice.icv ?? '—'}</span></Fact>
                <Fact label={t('invoices.detail.attempts')}><span className="num">{invoice.attempts}</span></Fact>
                {invoice.next_retry_at && <Fact label={t('invoices.detail.nextRetry')}><span className="num">{formatDateTime(invoice.next_retry_at, lang)}</span></Fact>}
                <Fact label={t('invoices.detail.uuid')}><span className="ltr block break-all text-start text-xs">{invoice.uuid}</span></Fact>
                {invoice.invoice_hash && <Fact label={t('invoices.detail.hash')}><span className="ltr block break-all text-start text-xs">{invoice.invoice_hash}</span></Fact>}
              </dl>
            </Card>

            {(invoice.qr_code || invoice.cleared_qr_code) && (
              <Card className="p-5">
                <h2 className="mb-1 text-base font-semibold text-slate-900">{t('invoices.detail.qr')}</h2>
                <p className="mb-3 text-xs text-slate-500">{t('invoices.detail.qrHelp')}</p>
                <div className="flex flex-wrap gap-4">
                  {invoice.cleared_qr_code && <figure><QrImage text={invoice.cleared_qr_code} label={t('invoices.detail.qrZatca')} size={170} /><figcaption className="mt-1 text-xs font-medium text-slate-600">{t('invoices.detail.qrZatca')}</figcaption></figure>}
                  {invoice.qr_code && <figure><QrImage text={invoice.qr_code} label={t('invoices.detail.qrOurs')} size={invoice.cleared_qr_code ? 120 : 170} /><figcaption className="mt-1 text-xs font-medium text-slate-600">{t('invoices.detail.qrOurs')}</figcaption></figure>}
                </div>
              </Card>
            )}

            {(invoice.links.xml || invoice.links.cleared_xml) && (
              <Card className="p-5">
                <h2 className="mb-3 text-base font-semibold text-slate-900">{t('invoices.detail.downloads')}</h2>
                <div className="flex flex-col gap-2">
                  {invoice.links.xml && <Button variant="secondary" icon={<Download className="size-4" />} loading={downloading === 'xml'} onClick={() => void download('xml')}>{t('invoices.detail.signedXml')}</Button>}
                  {invoice.links.cleared_xml && (
                    <>
                      <Button variant="secondary" icon={<Download className="size-4" />} loading={downloading === 'cleared-xml'} onClick={() => void download('cleared-xml')}>{t('invoices.detail.clearedXml')}</Button>
                      <p className="text-xs text-slate-500">{t('invoices.detail.clearedHelp')}</p>
                    </>
                  )}
                </div>
              </Card>
            )}
          </div>
        </div>
      </div>
    </>
  )
}
