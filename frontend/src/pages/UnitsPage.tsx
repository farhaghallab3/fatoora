import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Server } from 'lucide-react'
import * as services from '../api/services'
import type { EGSUnit, OnboardingStatus } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { Modal } from '../components/ui/Modal'
import { VatGroupTinFix } from '../features/onboarding/VatGroupTin'
import { isVatGroup } from '../lib/vat'
import { Card, EmptyState, ErrorBanner, PageHeader, Skeleton } from '../components/ui/Card'
import { useToast } from '../components/ui/toast-context'
import { errorMessage } from '../lib/errors'
import { formatDate, type Lang } from '../lib/format'

const STATUS_TONE: Record<OnboardingStatus, string> = {
  not_started: 'bg-slate-100 text-slate-700 ring-slate-200',
  csr_generated: 'bg-accent-50 text-accent-800 ring-accent-200',
  compliance_csid: 'bg-accent-50 text-accent-800 ring-accent-200',
  compliance_checked: 'bg-accent-50 text-accent-800 ring-accent-200',
  production_csid: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
  failed: 'bg-red-50 text-red-700 ring-red-200',
}

function certificateCell(unit: EGSUnit, lang: Lang, t: (key: string, o?: Record<string, unknown>) => string) {
  if (!unit.certificate_expires_at) return '—'
  const days = Math.floor((new Date(unit.certificate_expires_at).getTime() - Date.now()) / 86_400_000)
  const tone = days < 0 ? 'text-red-700' : days <= 30 ? 'text-amber-700' : 'text-slate-600'
  return (
    <span className={`num ${tone}`}>
      {formatDate(unit.certificate_expires_at, lang)}
      <span className="block text-xs">{days < 0 ? t('units.expired') : t('units.daysLeft', { days })}</span>
    </span>
  )
}

export default function UnitsPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { canWrite, organization } = useAuth()
  const vatGroup = isVatGroup(organization?.vat_number)
  const [editing, setEditing] = useState<EGSUnit | null>(null) // the unit whose VAT group member TIN is being edited
  const toast = useToast()
  const queryClient = useQueryClient()
  const units = useQuery({ queryKey: ['units'], queryFn: services.listUnits })
  const resume = useMutation({
    mutationFn: (id: number) => services.resumeQueue(id),
    onSuccess: () => {
      toast.push(t('units.resumed'), 'success')
      void queryClient.invalidateQueries({ queryKey: ['units'] })
      void queryClient.invalidateQueries({ queryKey: ['stats'] })
    },
    onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error'),
  })

  return (
    <>
      <PageHeader
        title={t('units.title')}
        description={t('units.description')}
        actions={canWrite && <Link to="/onboarding" className="inline-flex h-10 items-center gap-2 rounded-lg bg-accent-700 px-4 text-sm font-medium text-white hover:bg-accent-800"><Plus className="size-4" />{t('units.add')}</Link>}
      />
      {units.isError ? (
        <ErrorBanner>{t('units.loadFailed')}</ErrorBanner>
      ) : (
        <Card className="overflow-hidden">
          {units.isPending ? (
            <div className="space-y-3 p-5">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>
          ) : units.data.length === 0 ? (
            <EmptyState icon={<Server className="size-6" />} title={t('units.empty.title')} body={t('units.empty.body')} action={<Link to="/onboarding" className="text-sm font-semibold text-accent-700 underline">{t('units.empty.cta')}</Link>} />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[44rem] text-sm">
                <thead className="bg-slate-50 text-xs font-semibold text-slate-500">
                  <tr>
                    <th className="px-4 py-3 text-start">{t('units.columns.name')}</th>
                    <th className="px-4 py-3 text-start">{t('units.columns.types')}</th>
                    <th className="px-4 py-3 text-start">{t('units.columns.status')}</th>
                    <th className="px-4 py-3 text-start">{t('units.columns.certificate')}</th>
                    <th className="px-4 py-3 text-end">{t('units.columns.counter')}</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {units.data.map((unit) => (
                    <tr key={unit.id} data-testid={`unit-${unit.id}`}>
                      <td className="px-4 py-3.5 font-semibold text-slate-900">
                        {unit.name}
                        {vatGroup && (
                          <span className={`num ltr mt-0.5 block text-start text-xs font-normal ${unit.vat_group_member_tin ? 'text-slate-500' : 'text-amber-700'}`}>
                            {unit.vat_group_member_tin ? t('onboarding.vatGroup.tinShort', { tin: unit.vat_group_member_tin }) : t('onboarding.vatGroup.missing')}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 text-slate-600">{t(`units.types.${unit.invoice_types}`)}</td>
                      <td className="px-4 py-3.5">
                        <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${STATUS_TONE[unit.onboarding_status]}`}>{t(`units.status.${unit.onboarding_status}`)}</span>
                        {unit.queue_paused_at && <span className="ms-2 inline-flex rounded-full bg-orange-50 px-2.5 py-0.5 text-xs font-medium text-orange-800 ring-1 ring-inset ring-orange-200">{t('units.paused')}</span>}
                      </td>
                      <td className="px-4 py-3.5">{certificateCell(unit, lang, t as never)}</td>
                      <td className="num px-4 py-3.5 text-end text-slate-700">{unit.icv_counter}</td>
                      <td className="px-4 py-3.5 text-end">
                        <div className="flex justify-end gap-2">
                          {vatGroup && canWrite && <Button size="sm" variant="secondary" onClick={() => setEditing(unit)}>{t('onboarding.vatGroup.edit')}</Button>}
                          {unit.queue_paused_at && canWrite && <Button size="sm" variant="secondary" loading={resume.isPending} onClick={() => resume.mutate(unit.id)}>{t('units.resume')}</Button>}
                          <Link to={`/onboarding/${unit.id}`} className="inline-flex h-8 items-center rounded-lg border border-slate-300 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50">
                            {unit.onboarding_status === 'production_csid' ? t('units.open') : t('units.continue')}
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      {editing && (
        <Modal title={t('onboarding.vatGroup.editTitle')} onClose={() => setEditing(null)}>
          <VatGroupTinFix unit={editing} canWrite={canWrite} explain={false} onSaved={() => { setEditing(null); void queryClient.invalidateQueries({ queryKey: ['units'] }) }} />
        </Modal>
      )}
    </>
  )
}
