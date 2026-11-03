import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { KeyRound, Plus } from 'lucide-react'
import * as services from '../api/services'
import type { APIKey } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { Card, EmptyState, ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { TextField } from '../components/ui/Field'
import { ConfirmDialog, Modal } from '../components/ui/Modal'
import { ShowOnceModal } from '../components/ui/ShowOnceModal'
import { useToast } from '../components/ui/toast-context'
import { errorMessage } from '../lib/errors'
import { formatDateTime, type Lang } from '../lib/format'

export default function ApiKeysPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { canWrite } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const keys = useQuery({ queryKey: ['api-keys'], queryFn: services.listApiKeys })

  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [nameError, setNameError] = useState('')
  // The full key lives only in this state, only until the user confirms they saved it.
  const [shownKey, setShownKey] = useState<string | null>(null)
  const [revoking, setRevoking] = useState<APIKey | null>(null)

  const create = useMutation({
    mutationFn: () => services.createApiKey(name.trim()),
    onSuccess: (created) => {
      setCreating(false)
      setName('')
      setShownKey(created.key)
      toast.push(t('keys.created'), 'success')
      void queryClient.invalidateQueries({ queryKey: ['api-keys'] })
    },
    onError: (e) => setNameError(errorMessage(e, lang, t('common.errors.unknown'))),
  })
  const revoke = useMutation({
    mutationFn: (id: number) => services.revokeApiKey(id),
    onSuccess: () => {
      setRevoking(null)
      toast.push(t('keys.revoked_ok'), 'success')
      void queryClient.invalidateQueries({ queryKey: ['api-keys'] })
    },
    onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error'),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!name.trim()) return setNameError(t('common.validation.required'))
    setNameError('')
    create.mutate()
  }

  const openCreate = () => {
    setName('')
    setNameError('')
    setCreating(true)
  }

  return (
    <>
      <PageHeader title={t('keys.title')} description={t('keys.description')} actions={canWrite && <Button icon={<Plus className="size-4" />} onClick={openCreate}>{t('keys.create')}</Button>} />
      {!canWrite && <Notice tone="info" className="mb-4">{t('common.viewerNotice')}</Notice>}

      {keys.isError ? (
        <ErrorBanner>{t('keys.loadFailed')}</ErrorBanner>
      ) : (
        <Card className="overflow-hidden">
          {keys.isPending ? (
            <div className="space-y-3 p-5">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>
          ) : keys.data.length === 0 ? (
            <EmptyState icon={<KeyRound className="size-6" />} title={t('keys.empty.title')} body={t('keys.empty.body')} action={canWrite && <Button onClick={openCreate}>{t('keys.empty.cta')}</Button>} />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm">
                <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
                  <tr>
                    <th className="px-4 py-3 text-start">{t('keys.columns.name')}</th>
                    <th className="px-4 py-3 text-start">{t('keys.columns.key')}</th>
                    <th className="px-4 py-3 text-start">{t('keys.columns.mode')}</th>
                    <th className="px-4 py-3 text-start">{t('keys.columns.lastUsed')}</th>
                    <th className="px-4 py-3 text-start">{t('keys.columns.status')}</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {keys.data.map((key) => (
                    <tr key={key.id} className={key.is_active ? '' : 'opacity-60'}>
                      <td className="px-4 py-3.5 font-semibold text-slate-900">{key.name}</td>
                      <td className="px-4 py-3.5"><code className="ltr rounded bg-slate-100 px-2 py-1 text-xs">{key.prefix}…</code></td>
                      <td className="px-4 py-3.5 text-slate-600">{t(`keys.mode.${key.mode}`)}</td>
                      <td className="num px-4 py-3.5 text-slate-600">{key.last_used_at ? formatDateTime(key.last_used_at, lang) : t('keys.neverUsed')}</td>
                      <td className="px-4 py-3.5">
                        <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${key.is_active ? 'bg-emerald-50 text-emerald-800 ring-emerald-200' : 'bg-slate-100 text-slate-600 ring-slate-200'}`}>{key.is_active ? t('keys.active') : t('keys.revoked')}</span>
                      </td>
                      <td className="px-4 py-3.5 text-end">{canWrite && key.is_active && <Button size="sm" variant="ghost" className="text-red-700 hover:bg-red-50" onClick={() => setRevoking(key)}>{t('common.actions.revoke')}</Button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {creating && (
        <Modal
          title={t('keys.createDialog.title')}
          onClose={() => setCreating(false)}
          footer={<><Button variant="secondary" onClick={() => setCreating(false)}>{t('common.actions.cancel')}</Button><Button loading={create.isPending} onClick={() => submit({ preventDefault: () => undefined } as FormEvent)}>{t('keys.createDialog.submit')}</Button></>}
        >
          <form onSubmit={submit} noValidate>
            <TextField autoFocus label={t('keys.createDialog.name')} placeholder={t('keys.createDialog.namePlaceholder')} hint={t('keys.createDialog.hint')} value={name} onChange={(e) => setName(e.target.value)} error={nameError} />
          </form>
        </Modal>
      )}

      {shownKey && <ShowOnceModal title={t('keys.shown.title')} secretLabel={t('keys.shown.label')} secret={shownKey} onClose={() => setShownKey(null)} />}

      {revoking && (
        <ConfirmDialog
          title={t('keys.revokeDialog.title')}
          body={t('keys.revokeDialog.body', { name: revoking.name })}
          confirmLabel={t('keys.revokeDialog.confirm')}
          loading={revoke.isPending}
          onCancel={() => setRevoking(null)}
          onConfirm={() => revoke.mutate(revoking.id)}
        />
      )}
    </>
  )
}
