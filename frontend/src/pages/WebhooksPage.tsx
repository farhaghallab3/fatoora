import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Send, Trash2, Webhook as WebhookIcon } from 'lucide-react'
import * as services from '../api/services'
import { WEBHOOK_EVENTS, type WebhookDelivery, type WebhookEndpoint } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { Card, EmptyState, ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { TextField } from '../components/ui/Field'
import { ConfirmDialog, Modal } from '../components/ui/Modal'
import { ShowOnceModal } from '../components/ui/ShowOnceModal'
import { useToast } from '../components/ui/toast-context'
import { errorMessage, fieldErrors } from '../lib/errors'
import { formatDateTime, type Lang } from '../lib/format'

const eventKey = (event: string) => event.replace(/\./g, '_')

function DeliveryLog({ endpointId, lang }: { endpointId: number; lang: Lang }) {
  const { t } = useTranslation()
  const log = useQuery({ queryKey: ['deliveries', endpointId], queryFn: () => services.listDeliveries(endpointId), refetchInterval: 10_000 })
  if (log.isPending) return <Skeleton className="m-4 h-24" />
  if (log.isError) return <ErrorBanner className="m-4">{t('webhooks.loadFailed')}</ErrorBanner>
  if (log.data.results.length === 0) return <p className="px-5 py-6 text-center text-sm text-slate-500">{t('webhooks.deliveries.empty')}</p>
  const tone: Record<WebhookDelivery['status'], string> = {
    success: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
    pending: 'bg-blue-50 text-blue-700 ring-blue-200',
    failed: 'bg-red-50 text-red-700 ring-red-200',
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
          <tr>
            <th className="px-4 py-2.5 text-start">{t('webhooks.deliveries.event')}</th>
            <th className="px-4 py-2.5 text-start">{t('webhooks.deliveries.status')}</th>
            <th className="px-4 py-2.5 text-start">{t('webhooks.deliveries.http')}</th>
            <th className="px-4 py-2.5 text-start">{t('webhooks.deliveries.attempts')}</th>
            <th className="px-4 py-2.5 text-start">{t('webhooks.deliveries.time')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {log.data.results.map((d) => (
            <tr key={d.id} data-testid="delivery-row">
              <td className="px-4 py-2.5">{t(`webhooks.events.${eventKey(d.event)}`, { defaultValue: d.event })}</td>
              <td className="px-4 py-2.5">
                <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${tone[d.status]}`}>{t(`webhooks.deliveries.states.${d.status}`)}</span>
                {d.error && <span className="ltr block text-start text-xs text-slate-400">{d.error}</span>}
              </td>
              <td className="num px-4 py-2.5">{d.response_status_code ?? '—'}</td>
              <td className="num px-4 py-2.5">{d.attempt_count}</td>
              <td className="num px-4 py-2.5 text-slate-500">{formatDateTime(d.created_at, lang)}{d.next_attempt_at && d.status === 'pending' && <span className="block text-xs">{t('webhooks.deliveries.next')}: {formatDateTime(d.next_attempt_at, lang)}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function WebhooksPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { canWrite } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const hooks = useQuery({ queryKey: ['webhooks'], queryFn: services.listWebhooks })

  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState({ url: '', description: '', events: [] as string[] })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [secret, setSecret] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<WebhookEndpoint | null>(null)
  const [openLog, setOpenLog] = useState<number | null>(null)
  const [testing, setTesting] = useState<number | null>(null)

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['webhooks'] })

  const create = useMutation({
    mutationFn: () => services.createWebhook({ url: form.url.trim(), description: form.description.trim(), events: form.events }),
    onSuccess: (created) => {
      setCreating(false)
      setSecret(created.secret ?? null)
      toast.push(t('webhooks.created'), 'success')
      refresh()
    },
    onError: (e) => {
      const fields = fieldErrors(e, lang)
      setErrors(Object.keys(fields).length ? fields : { url: errorMessage(e, lang, t('common.errors.unknown')) })
    },
  })
  const toggle = useMutation({ mutationFn: (h: WebhookEndpoint) => services.patchWebhook(h.id, { is_active: !h.is_active }), onSuccess: refresh, onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error') })
  const remove = useMutation({
    mutationFn: (id: number) => services.deleteWebhook(id),
    onSuccess: () => {
      setDeleting(null)
      toast.push(t('webhooks.deleted'), 'success')
      refresh()
    },
    onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error'),
  })

  const sendTest = async (hook: WebhookEndpoint) => {
    setTesting(hook.id)
    try {
      const delivery = await services.testWebhook(hook.id)
      if (delivery.status === 'success') toast.push(t('webhooks.testOk', { code: delivery.response_status_code }), 'success')
      else toast.push(t('webhooks.testFailed', { reason: delivery.error || delivery.response_status_code || '—' }), 'error')
      void queryClient.invalidateQueries({ queryKey: ['deliveries', hook.id] })
      setOpenLog(hook.id)
    } catch (e) {
      toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error')
    } finally {
      setTesting(null)
    }
  }

  const submit = (event?: FormEvent) => {
    event?.preventDefault()
    if (!/^https?:\/\/.+/i.test(form.url.trim())) return setErrors({ url: t('common.validation.url') })
    setErrors({})
    create.mutate()
  }
  const toggleEvent = (event: string) => setForm((f) => ({ ...f, events: f.events.includes(event) ? f.events.filter((e) => e !== event) : [...f.events, event] }))
  const openCreate = () => {
    setForm({ url: '', description: '', events: [] })
    setErrors({})
    setCreating(true)
  }

  return (
    <>
      <PageHeader title={t('webhooks.title')} description={t('webhooks.description')} actions={canWrite && <Button icon={<Plus className="size-4" />} onClick={openCreate}>{t('webhooks.create')}</Button>} />
      {!canWrite && <Notice tone="warning" className="mb-4">{t('common.viewerNotice')}</Notice>}

      {hooks.isError ? (
        <ErrorBanner>{canWrite ? t('webhooks.loadFailed') : t('common.errors.forbidden')}</ErrorBanner>
      ) : hooks.isPending ? (
        <div className="space-y-3">{Array.from({ length: 2 }, (_, i) => <Skeleton key={i} className="h-28" />)}</div>
      ) : hooks.data.length === 0 ? (
        <Card><EmptyState icon={<WebhookIcon className="size-6" />} title={t('webhooks.empty.title')} body={t('webhooks.empty.body')} action={canWrite && <Button onClick={openCreate}>{t('webhooks.empty.cta')}</Button>} /></Card>
      ) : (
        <div className="space-y-4">
          {hooks.data.map((hook) => (
            <Card key={hook.id}>
              <div className="flex flex-wrap items-start justify-between gap-3 px-5 py-4">
                <div className="min-w-0">
                  <p className="ltr break-all text-start text-sm font-semibold text-slate-900">{hook.url}</p>
                  {hook.description && <p className="mt-0.5 text-sm text-slate-500">{hook.description}</p>}
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {hook.events.length === 0 ? <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600">{t('webhooks.allEvents')}</span> : hook.events.map((e) => <span key={e} className="rounded-md bg-accent-50 px-2 py-0.5 text-xs text-accent-800">{t(`webhooks.events.${eventKey(e)}`, { defaultValue: e })}</span>)}
                  </div>
                </div>
                <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${hook.is_active ? 'bg-emerald-50 text-emerald-800 ring-emerald-200' : 'bg-slate-100 text-slate-600 ring-slate-200'}`}>{hook.is_active ? t('webhooks.active') : t('webhooks.inactive')}</span>
              </div>
              <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 bg-slate-50 px-5 py-3">
                {canWrite && <Button size="sm" variant="secondary" icon={<Send className="size-4" />} loading={testing === hook.id} onClick={() => void sendTest(hook)}>{t('webhooks.test')}</Button>}
                <Button size="sm" variant="ghost" onClick={() => setOpenLog(openLog === hook.id ? null : hook.id)}>{openLog === hook.id ? t('webhooks.hideLog') : t('webhooks.log')}</Button>
                {canWrite && <Button size="sm" variant="ghost" loading={toggle.isPending && toggle.variables?.id === hook.id} onClick={() => toggle.mutate(hook)}>{hook.is_active ? t('webhooks.toggleOff') : t('webhooks.toggleOn')}</Button>}
                {canWrite && <Button size="sm" variant="ghost" className="ms-auto text-red-700 hover:bg-red-50" icon={<Trash2 className="size-4" />} onClick={() => setDeleting(hook)}>{t('webhooks.delete')}</Button>}
              </div>
              {openLog === hook.id && (
                <div className="border-t border-slate-100">
                  <h3 className="px-5 pt-4 text-sm font-semibold text-slate-900">{t('webhooks.deliveries.title')}</h3>
                  <DeliveryLog endpointId={hook.id} lang={lang} />
                </div>
              )}
            </Card>
          ))}
        </div>
      )}

      {creating && (
        <Modal
          size="lg"
          title={t('webhooks.createDialog.title')}
          onClose={() => setCreating(false)}
          footer={<><Button variant="secondary" onClick={() => setCreating(false)}>{t('common.actions.cancel')}</Button><Button loading={create.isPending} onClick={() => submit()}>{t('webhooks.createDialog.submit')}</Button></>}
        >
          <form onSubmit={submit} noValidate className="space-y-4">
            <TextField label={t('webhooks.createDialog.url')} ltr placeholder="https://example.com/fatoora/webhook" hint={t('webhooks.createDialog.urlHint')} value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} error={errors.url} />
            <TextField label={t('webhooks.createDialog.description')} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} error={errors.description} />
            <fieldset>
              <legend className="mb-1 text-sm font-medium text-slate-700">{t('webhooks.createDialog.events')}</legend>
              <p className="mb-2 text-xs text-slate-500">{t('webhooks.createDialog.eventsHint')}</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {WEBHOOK_EVENTS.map((event) => (
                  <label key={event} className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-50">
                    <input type="checkbox" checked={form.events.includes(event)} onChange={() => toggleEvent(event)} className="size-4 rounded border-slate-300" />
                    {t(`webhooks.events.${eventKey(event)}`)}
                  </label>
                ))}
              </div>
              {errors.events && <p role="alert" className="mt-1 text-xs font-medium text-red-600">{errors.events}</p>}
            </fieldset>
          </form>
        </Modal>
      )}

      {secret && <ShowOnceModal title={t('webhooks.shown.title')} secretLabel={t('webhooks.shown.label')} secret={secret} onClose={() => setSecret(null)} />}

      {deleting && (
        <ConfirmDialog
          title={t('webhooks.deleteDialog.title')}
          body={<span>{t('webhooks.deleteDialog.body', { url: deleting.url })}</span>}
          confirmLabel={t('webhooks.deleteDialog.confirm')}
          loading={remove.isPending}
          onCancel={() => setDeleting(null)}
          onConfirm={() => remove.mutate(deleting.id)}
        />
      )}
    </>
  )
}
