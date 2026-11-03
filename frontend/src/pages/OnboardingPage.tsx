import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import * as services from '../api/services'
import { useAuth } from '../auth/useAuth'
import { ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { ChecksPanel, CreatePanel, CsrPanel, DonePanel, OtpPanel, ProductionPanel } from '../features/onboarding/panels'
import { Stepper } from '../features/onboarding/Stepper'
import { SandboxVatBanner } from '../components/layout/SandboxVatBanner'
import { stepForStatus } from '../features/onboarding/steps'
import { isVatGroup } from '../lib/vat'

export default function OnboardingPage() {
  const { t } = useTranslation()
  const { unitId } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { canWrite, organization } = useAuth()

  const units = useQuery({ queryKey: ['units'], queryFn: services.listUnits, enabled: !unitId })
  const unit = useQuery({ queryKey: ['unit', unitId], queryFn: () => services.getUnit(unitId!), enabled: Boolean(unitId) })
  const info = useQuery({ queryKey: ['onboarding', unitId], queryFn: () => services.getOnboarding(unitId!), enabled: Boolean(unitId) })

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['unit', unitId] }),
      queryClient.invalidateQueries({ queryKey: ['onboarding', unitId] }),
      queryClient.invalidateQueries({ queryKey: ['units'] }),
      queryClient.invalidateQueries({ queryKey: ['stats'] }),
    ])
  }

  // /onboarding without a unit: resume the first unfinished one, or start by creating one.
  if (!unitId) {
    if (units.isPending) return <Skeleton className="h-64" />
    const pending = units.data?.find((u) => u.onboarding_status !== 'production_csid')
    if (pending) return <Navigate to={`/onboarding/${pending.id}`} replace />
    return (
      <>
        <PageHeader title={t('onboarding.title')} description={t('onboarding.subtitle')} />
        <SandboxVatBanner className="mb-4" />
        <div className="mb-6"><Stepper current="create" /></div>
        <CreatePanel vatGroup={isVatGroup(organization?.vat_number)} hasOnboardedUnits={(units.data?.length ?? 0) > 0} onCreated={(created) => void queryClient.invalidateQueries({ queryKey: ['units'] }).then(() => navigate(`/onboarding/${created.id}`))} />
      </>
    )
  }

  if (unit.isError || info.isError) return <ErrorBanner>{t('onboarding.loadFailed')}</ErrorBanner>
  if (!unit.data || !info.data) return <Skeleton className="h-96" />

  const step = stepForStatus(unit.data.onboarding_status, info.data.has_csr)
  const sandbox = organization?.environment === 'sandbox'

  return (
    <>
      <PageHeader title={t('onboarding.title')} description={`${unit.data.name} — ${t('onboarding.subtitle')}`} />
      <SandboxVatBanner className="mb-4" />
      {!canWrite && <Notice tone="warning" className="mb-4">{t('onboarding.viewerOnly')}</Notice>}
      <div className="mb-6"><Stepper current={step} /></div>
      {step === 'csr' && <CsrPanel unit={unit.data} canWrite={canWrite} onDone={refresh} />}
      {step === 'otp' && <OtpPanel unit={unit.data} canWrite={canWrite} sandbox={sandbox} onDone={refresh} />}
      {step === 'checks' && <ChecksPanel unit={unit.data} canWrite={canWrite} onDone={refresh} />}
      {step === 'production' && <ProductionPanel unit={unit.data} canWrite={canWrite} onDone={refresh} />}
      {step === 'done' && <DonePanel unit={unit.data} />}
    </>
  )
}
