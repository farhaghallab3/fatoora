import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FileText, FlaskConical } from 'lucide-react'
import * as services from '../api/services'
import type { InvoiceFilters } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { DemoBadge } from '../components/ui/DemoBadge'
import { DemoInvoiceModal } from '../features/invoices/DemoInvoiceModal'
import { canSendDemo } from '../lib/demo'
import { Card, EmptyState, ErrorBanner, PageHeader, Skeleton } from '../components/ui/Card'
import { SelectField, TextField } from '../components/ui/Field'
import { Pagination } from '../components/ui/Pagination'
import { StatusBadge } from '../components/ui/StatusBadge'
import { formatDate, formatMoney, type Lang } from '../lib/format'

const STATUSES = ['validated', 'signed', 'submitting', 'reported', 'cleared', 'rejected', 'error']
const FILTER_KEYS = ['status', 'invoice_type', 'issue_date_from', 'issue_date_to', 'search'] as const

export default function InvoicesPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const navigate = useNavigate()
  const { organization, canWrite } = useAuth()
  const [demoOpen, setDemoOpen] = useState(false)
  const showDemo = canSendDemo(organization, canWrite) // owner/admin, sandbox or simulation only
  const [params, setParams] = useSearchParams()
  const page = Number(params.get('page') ?? '1') || 1
  const filters: InvoiceFilters = { page }
  for (const key of FILTER_KEYS) {
    const value = params.get(key)
    if (value) filters[key] = value
  }
  const [draft, setDraft] = useState({ search: filters.search ?? '', status: filters.status ?? '', invoice_type: filters.invoice_type ?? '', from: filters.issue_date_from ?? '', to: filters.issue_date_to ?? '' })

  const query = useQuery({ queryKey: ['invoices', filters], queryFn: () => services.listInvoices(filters), placeholderData: (previous) => previous })

  const apply = (event?: FormEvent) => {
    event?.preventDefault()
    const next = new URLSearchParams()
    if (draft.search.trim()) next.set('search', draft.search.trim())
    if (draft.status) next.set('status', draft.status)
    if (draft.invoice_type) next.set('invoice_type', draft.invoice_type)
    if (draft.from) next.set('issue_date_from', draft.from)
    if (draft.to) next.set('issue_date_to', draft.to)
    setParams(next)
  }
  const reset = () => {
    setDraft({ search: '', status: '', invoice_type: '', from: '', to: '' })
    setParams(new URLSearchParams())
  }
  const goToPage = (next: number) => {
    const copy = new URLSearchParams(params)
    copy.set('page', String(next))
    setParams(copy)
  }
  const filtered = FILTER_KEYS.some((k) => params.get(k))

  return (
    <>
      <PageHeader
        title={t('invoices.title')}
        description={t('invoices.description')}
        actions={showDemo && <Button variant="secondary" icon={<FlaskConical className="size-4" />} onClick={() => setDemoOpen(true)}>{t('invoices.demo.button')}</Button>}
      />
      {demoOpen && showDemo && <DemoInvoiceModal onClose={() => setDemoOpen(false)} />}
      <Card className="mb-4 p-4">
        <form onSubmit={apply} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <TextField className="lg:col-span-2" label={t('invoices.filters.search')} placeholder={t('invoices.filters.searchPlaceholder')} value={draft.search} onChange={(e) => setDraft({ ...draft, search: e.target.value })} />
          <SelectField label={t('invoices.filters.status')} value={draft.status} onChange={(e) => setDraft({ ...draft, status: e.target.value })}>
            <option value="">{t('invoices.filters.all')}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{t(`common.status.${s}`)}</option>)}
          </SelectField>
          <SelectField label={t('invoices.filters.type')} value={draft.invoice_type} onChange={(e) => setDraft({ ...draft, invoice_type: e.target.value })}>
            <option value="">{t('invoices.filters.all')}</option>
            <option value="standard">{t('common.type.standard')}</option>
            <option value="simplified">{t('common.type.simplified')}</option>
          </SelectField>
          <TextField label={t('invoices.filters.from')} type="date" ltr value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
          <TextField label={t('invoices.filters.to')} type="date" ltr value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />
          <div className="flex gap-2 sm:col-span-2 lg:col-span-6">
            <Button type="submit">{t('invoices.filters.apply')}</Button>
            {filtered && <Button variant="ghost" onClick={reset}>{t('invoices.filters.reset')}</Button>}
          </div>
        </form>
      </Card>

      {query.isError ? (
        <ErrorBanner>{t('invoices.loadFailed')}</ErrorBanner>
      ) : (
        <Card className="overflow-hidden">
          {/* Phones (< 640px): one card per invoice. From sm up: the table, inside its own horizontal scroller. */}
          <ul className="divide-y divide-slate-100 sm:hidden" data-testid="invoice-cards">
            {query.isPending
              ? Array.from({ length: 5 }, (_, i) => <li key={i} className="space-y-2 px-4 py-4"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></li>)
              : query.data.results.map((invoice) => (
                  <li key={invoice.uuid}>
                    <Link to={`/invoices/${invoice.uuid}`} className="block space-y-1.5 px-4 py-3.5 hover:bg-slate-50">
                      <div className="flex items-start justify-between gap-3">
                        <span className="ltr min-w-0 break-all text-start font-semibold text-accent-800">{invoice.invoice_number}{invoice.is_demo && <> <DemoBadge /></>}</span>
                        <span className="shrink-0"><StatusBadge status={invoice.status} /></span>
                      </div>
                      <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="min-w-0 text-slate-600">{t(`common.docType.${invoice.document_type}`)} · {t(`common.type.${invoice.invoice_type}`)}</span>
                        <span className="num shrink-0 font-medium text-slate-900">{formatMoney(invoice.payable_amount, lang)}</span>
                      </div>
                      <div className="num text-xs text-slate-500">{formatDate(invoice.issue_date, lang)}</div>
                    </Link>
                  </li>
                ))}
          </ul>
          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full min-w-[44rem] text-sm">
              <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-start">{t('invoices.columns.number')}</th>
                  <th className="px-4 py-3 text-start">{t('invoices.columns.type')}</th>
                  <th className="px-4 py-3 text-start">{t('invoices.columns.issueDate')}</th>
                  <th className="px-4 py-3 text-end">{t('invoices.columns.amount')}</th>
                  <th className="px-4 py-3 text-start">{t('invoices.columns.status')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.isPending
                  ? Array.from({ length: 6 }, (_, i) => (
                      <tr key={i}>{Array.from({ length: 5 }, (_, j) => <td key={j} className="px-4 py-3.5"><Skeleton className="h-4" /></td>)}</tr>
                    ))
                  : query.data.results.map((invoice) => (
                      <tr key={invoice.uuid} onClick={() => navigate(`/invoices/${invoice.uuid}`)} className="cursor-pointer hover:bg-slate-50">
                        <td className="px-4 py-3.5">
                          <Link to={`/invoices/${invoice.uuid}`} onClick={(e) => e.stopPropagation()} className="ltr block text-start font-semibold text-accent-800 hover:underline">{invoice.invoice_number}</Link>
                          {invoice.is_demo && <DemoBadge />}
                          <span className="ltr block text-start text-xs text-slate-400">{invoice.external_id}</span>
                        </td>
                        <td className="px-4 py-3.5 text-slate-600">
                          {t(`common.docType.${invoice.document_type}`)}
                          <span className="block text-xs text-slate-400">{t(`common.type.${invoice.invoice_type}`)}</span>
                        </td>
                        <td className="num px-4 py-3.5 text-slate-600">{formatDate(invoice.issue_date, lang)}</td>
                        <td className="num px-4 py-3.5 text-end font-medium text-slate-900">{formatMoney(invoice.payable_amount, lang)}</td>
                        <td className="px-4 py-3.5"><StatusBadge status={invoice.status} /></td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {query.data && query.data.results.length === 0 && (
            <EmptyState
              icon={<FileText className="size-6" />}
              title={t('invoices.empty.title')}
              body={filtered ? t('invoices.empty.filtered') : t('invoices.empty.body')}
              action={!filtered && <Link to="/docs" className="text-sm font-medium text-accent-700 underline">{t('invoices.empty.cta')}</Link>}
            />
          )}
          {query.data && query.data.count > 0 && <Pagination page={page} count={query.data.count} onPage={goToPage} />}
        </Card>
      )}
    </>
  )
}
