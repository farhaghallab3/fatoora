import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, CheckCircle2, CircleDashed, ExternalLink, KeyRound, ShieldCheck, XCircle } from 'lucide-react'
import * as services from '../../api/services'
import type { ComplianceResponse, ComplianceResult, EGSUnit, InvoiceTypes, OnboardingError } from '../../api/types'
import { Button, Spinner } from '../../components/ui/Button'
import { Card, ErrorBanner, Notice } from '../../components/ui/Card'
import { SelectField, TextField } from '../../components/ui/Field'
import { errorBody, errorMessage, pick } from '../../lib/errors'
import { formatDateTime, type Lang } from '../../lib/format'
import * as v from '../../lib/validators'
import { isVatGroup } from '../../lib/vat'
import { useAuth } from '../../auth/useAuth'
import { VatGroupTinField, VatGroupTinFix } from './VatGroupTin'
import { expectedChecks } from './steps'

/** The backend message in the current language plus ZATCA's own detail, when ZATCA answered. */
function describeError(err: unknown, lang: Lang, fallback: string, zatcaLabel: (detail: string) => string): string {
  const base = errorMessage(err, lang, fallback)
  const zatca = errorBody(err)?.zatca
  const detail = zatca?.message || zatca?.code
  return detail && !base.includes(detail) ? `${base} — ${zatcaLabel(detail)}` : base
}

export function PanelError({ error }: { error: unknown }) {
  const { t, i18n } = useTranslation()
  if (!error) return null
  return <ErrorBanner className="mt-4">{describeError(error, i18n.language as Lang, t('common.errors.network'), (d) => t('onboarding.error.zatca', { detail: d }))}</ErrorBanner>
}

/** The error the backend stored on the unit at the last failed step (survives a reload). */
export function StoredError({ error }: { error: OnboardingError | null }) {
  const { t, i18n } = useTranslation()
  if (!error) return null
  const lang = i18n.language as Lang
  const detail = error.zatca?.message || error.zatca?.code
  return (
    <ErrorBanner className="mt-4">
      <p className="font-semibold">{t('onboarding.error.lastError')}</p>
      <p>{pick(error, lang)}</p>
      {detail && <p className="mt-1 text-xs opacity-80">{t('onboarding.error.zatca', { detail })}</p>}
    </ErrorBanner>
  )
}

function PanelShell({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <Card className="p-6">
      <div className="mb-4 flex items-center gap-3">
        <span className="flex size-10 items-center justify-center rounded-xl bg-accent-50 text-accent-700">{icon}</span>
        <h2 className="text-lg font-bold text-slate-900">{title}</h2>
      </div>
      {children}
    </Card>
  )
}

// --- 1. create ---------------------------------------------------------------------------------------------
export function CreatePanel({ onCreated, hasOnboardedUnits, vatGroup = false }: { onCreated: (unit: EGSUnit) => void; hasOnboardedUnits: boolean; vatGroup?: boolean }) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [types, setTypes] = useState<InvoiceTypes>('both')
  const [tin, setTin] = useState('')
  const [error, setError] = useState('')
  const [tinError, setTinError] = useState('')
  const create = useMutation({
    mutationFn: () => services.createUnit({ name: name.trim(), invoice_types: types, ...(vatGroup ? { vat_group_member_tin: tin.trim() } : {}) }),
    onSuccess: onCreated,
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const problem = v.text(name)
    const tinProblem = vatGroup ? v.tin(tin) : null // VAT group (11th digit of the VAT number is 1): the member TIN is required
    setError(problem ? t(problem) : '')
    setTinError(tinProblem ? t(tinProblem) : '')
    if (!problem && !tinProblem) create.mutate()
  }

  return (
    <PanelShell icon={<KeyRound className="size-5" />} title={t('onboarding.create.title')}>
      <p className="mb-4 text-sm text-slate-600">{t('onboarding.create.body')}</p>
      {hasOnboardedUnits && <Notice tone="success" className="mb-4">{t('onboarding.create.unitsExist')}</Notice>}
      <form onSubmit={submit} noValidate className="grid gap-4 sm:grid-cols-2">
        <TextField label={t('onboarding.create.name')} placeholder={t('onboarding.create.namePlaceholder')} value={name} onChange={(e) => setName(e.target.value)} error={error} />
        <SelectField label={t('onboarding.create.types')} hint={t('onboarding.create.typesHint')} value={types} onChange={(e) => setTypes(e.target.value as InvoiceTypes)}>
          <option value="both">{t('onboarding.create.both')}</option>
          <option value="standard_only">{t('onboarding.create.standard_only')}</option>
          <option value="simplified_only">{t('onboarding.create.simplified_only')}</option>
        </SelectField>
        {vatGroup && <VatGroupTinField className="sm:col-span-2" value={tin} onChange={setTin} error={tinError} />}
        <div className="sm:col-span-2">
          <Button type="submit" loading={create.isPending}>{t('onboarding.create.submit')}</Button>
          <PanelError error={create.error} />
        </div>
      </form>
    </PanelShell>
  )
}

// --- 2. CSR ---------------------------------------------------------------------------------------------------
export function CsrPanel({ unit, onDone, canWrite }: { unit: EGSUnit; onDone: () => void; canWrite: boolean }) {
  const { t } = useTranslation()
  const { organization } = useAuth()
  const generate = useMutation({ mutationFn: () => services.generateCsr(unit.id), onSuccess: onDone })
  // A VAT-group unit without the member TIN cannot get a CSR. Instead of a dead-end error, the TIN is asked for right here.
  const needsTin = isVatGroup(organization?.vat_number) && !unit.vat_group_member_tin
  const storedIsTinError = unit.onboarding_error?.code === 'vat_group_tin_required'
  const tinErrorFromRequest = errorBody(generate.error)?.code === 'vat_group_tin_required'
  return (
    <PanelShell icon={<ShieldCheck className="size-5" />} title={t('onboarding.csr.title')}>
      <p className="text-sm text-slate-600">{t('onboarding.csr.body')}</p>
      {needsTin ? (
        <div className="mt-4"><VatGroupTinFix unit={unit} canWrite={canWrite} onSaved={onDone} /></div>
      ) : (
        !storedIsTinError && <StoredError error={unit.onboarding_error} />
      )}
      <div className="mt-5">
        <Button onClick={() => generate.mutate()} loading={generate.isPending} disabled={!canWrite || needsTin}>{t('onboarding.csr.submit')}</Button>
        {!tinErrorFromRequest && <PanelError error={generate.error} />}
      </div>
    </PanelShell>
  )
}

// --- 3. OTP -> compliance CSID ----------------------------------------------------------------------------------
export function OtpPanel({ unit, onDone, canWrite, sandbox }: { unit: EGSUnit; onDone: () => void; canWrite: boolean; sandbox: boolean }) {
  const { t } = useTranslation()
  const [otp, setOtp] = useState('')
  const [error, setError] = useState('')
  const request = useMutation({ mutationFn: () => services.requestComplianceCsid(unit.id, otp.trim()), onSuccess: onDone })
  const steps = t('onboarding.otp.how', { returnObjects: true }) as string[]

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const problem = v.otp(otp)
    setError(problem ? t(problem) : '')
    if (!problem) request.mutate()
  }

  return (
    <PanelShell icon={<KeyRound className="size-5" />} title={t('onboarding.otp.title')}>
      <p className="text-sm text-slate-600">{t('onboarding.otp.intro')}</p>
      <ol className="my-4 space-y-2">
        {Array.isArray(steps) &&
          steps.map((step, index) => (
            <li key={step} className="flex gap-3 text-sm text-slate-700">
              <span className="num flex size-6 shrink-0 items-center justify-center rounded-full bg-accent-100 text-xs font-bold text-accent-800">{index + 1}</span>
              {step}
            </li>
          ))}
      </ol>
      <a href="https://fatoora.zatca.gov.sa/" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm font-semibold text-accent-700 hover:underline">
        {t('onboarding.otp.portal')}
        <ExternalLink className="size-4" />
      </a>
      {sandbox && <Notice tone="info" className="mt-4">{t('onboarding.otp.sandboxNote')}</Notice>}
      {unit.onboarding_status === 'failed' && <Notice tone="warning" className="mt-4">{t('onboarding.otp.retryNote')}</Notice>}
      <StoredError error={unit.onboarding_error} />
      <form onSubmit={submit} noValidate className="mt-5 flex flex-wrap items-start gap-3">
        <TextField className="w-48" label={t('onboarding.otp.label')} ltr inputMode="numeric" maxLength={6} autoComplete="one-time-code" hint={t('onboarding.otp.hint')} value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))} error={error} />
        <Button type="submit" className="mt-6" loading={request.isPending} disabled={!canWrite}>{t('onboarding.otp.submit')}</Button>
      </form>
      <PanelError error={request.error} />
    </PanelShell>
  )
}

// --- 4. compliance checks ------------------------------------------------------------------------------------------
type RowState = 'pending' | 'running' | 'passed' | 'warning' | 'failed'

function rowFor(result: ComplianceResult | undefined, running: boolean): RowState {
  if (!result) return running ? 'running' : 'pending'
  if (!result.passed) return 'failed'
  return result.warnings.length ? 'warning' : 'passed'
}

const ROW_ICON: Record<RowState, React.ReactNode> = {
  pending: <CircleDashed className="size-5 text-slate-400" />,
  running: <Spinner className="size-5 text-blue-600" />,
  passed: <CheckCircle2 className="size-5 text-emerald-600" />,
  warning: <AlertTriangle className="size-5 text-amber-500" />,
  failed: <XCircle className="size-5 text-red-600" />,
}

export function ChecksPanel({ unit, onDone, canWrite }: { unit: EGSUnit; onDone: () => void; canWrite: boolean }) {
  const { t, i18n } = useTranslation()
  const docs = expectedChecks(unit.invoice_types)
  const [results, setResults] = useState<ComplianceResult[] | null>(null)
  const [revealed, setRevealed] = useState(0)
  const timer = useRef<number | undefined>(undefined)

  // The backend runs the sample documents in one locked transaction and answers when all are done, so each row
  // spins while the request runs and the results are then revealed one by one.
  const run = useMutation({
    mutationFn: () => services.runComplianceChecks(unit.id),
    onMutate: () => {
      setResults(null)
      setRevealed(0)
    },
    onSuccess: (response: ComplianceResponse) => setResults(response.results),
    onError: (err: unknown) => {
      // A failed batch answers 400 with the per-document results.
      const list = (errorBody(err)?.results as ComplianceResult[] | undefined) ?? null
      if (list) setResults(list)
    },
  })

  useEffect(() => {
    if (!results) return
    timer.current = window.setInterval(() => setRevealed((n) => (n < results.length ? n + 1 : n)), 220)
    return () => window.clearInterval(timer.current)
  }, [results])

  const allRevealed = results !== null && revealed >= results.length
  const passed = allRevealed && results.every((r) => r.passed)
  const failed = allRevealed && results.some((r) => !r.passed)

  useEffect(() => {
    if (!passed) return
    const id = window.setTimeout(onDone, 1200) // let the user see the green rows before the step changes
    return () => window.clearTimeout(id)
  }, [passed, onDone])

  const byDoc = new Map((results ?? []).slice(0, revealed).map((r) => [r.document, r]))
  const lang = i18n.language as Lang

  return (
    <PanelShell icon={<ShieldCheck className="size-5" />} title={t('onboarding.checks.title')}>
      <p className="text-sm text-slate-600">{t('onboarding.checks.body')}</p>
      <ul className="my-5 divide-y divide-slate-100 rounded-xl border border-slate-200" data-testid="checks-list">
        {docs.map((doc) => {
          const result = byDoc.get(doc)
          const state = rowFor(result, run.isPending)
          return (
            <li key={doc} data-check={doc} data-state={state} className="flex flex-wrap items-center gap-3 px-4 py-3">
              {ROW_ICON[state]}
              <span className="flex-1 text-sm font-medium text-slate-800">{t(`onboarding.checks.docs.${doc}`)}</span>
              <span className={`text-xs font-semibold ${state === 'failed' ? 'text-red-600' : state === 'passed' ? 'text-emerald-700' : state === 'warning' ? 'text-amber-700' : 'text-slate-500'}`}>
                {state === 'pending' && t('onboarding.checks.pending')}
                {state === 'running' && t('onboarding.checks.inProgress')}
                {state === 'passed' && t('onboarding.checks.passed')}
                {state === 'warning' && `${t('onboarding.checks.passedWarnings')} (${t('onboarding.checks.warningsCount', { count: result?.warnings.length ?? 0 })})`}
                {state === 'failed' && t('onboarding.checks.failed')}
              </span>
              {result && !result.passed && result.errors.length > 0 && (
                <ul className="w-full space-y-1 ps-8 text-xs text-red-700">
                  {result.errors.map((e, i) => (
                    <li key={i} className="ltr text-start">
                      <span className="font-semibold">{e.code}</span> {lang === 'ar' && e.message_ar ? e.message_ar : (e.message_en ?? e.message)}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>
      {run.isPending && <Notice tone="info">{t('onboarding.checks.running')}</Notice>}
      {passed && <Notice tone="success">{t('onboarding.checks.allPassed')}</Notice>}
      {failed && (
        <ErrorBanner>
          <p className="font-semibold">{t('onboarding.checks.failedTitle')}</p>
          <p>{t('onboarding.checks.failedBody')}</p>
        </ErrorBanner>
      )}
      {!results && <PanelError error={run.error} />}
      {!run.isPending && !passed && (
        <div className="mt-4">
          <Button onClick={() => run.mutate()} disabled={!canWrite}>{failed || run.isError ? t('onboarding.checks.runAgain') : t('onboarding.checks.run')}</Button>
        </div>
      )}
    </PanelShell>
  )
}

// --- 5. production CSID -----------------------------------------------------------------------------------------------
export function ProductionPanel({ unit, onDone, canWrite }: { unit: EGSUnit; onDone: () => void; canWrite: boolean }) {
  const { t } = useTranslation()
  const request = useMutation({ mutationFn: () => services.requestProductionCsid(unit.id), onSuccess: onDone })
  return (
    <PanelShell icon={<ShieldCheck className="size-5" />} title={t('onboarding.production.title')}>
      <p className="text-sm text-slate-600">{t('onboarding.production.body')}</p>
      <StoredError error={unit.onboarding_error} />
      <div className="mt-5">
        <Button onClick={() => request.mutate()} loading={request.isPending} disabled={!canWrite}>{t('onboarding.production.submit')}</Button>
        <PanelError error={request.error} />
      </div>
    </PanelShell>
  )
}

// --- 6. done -------------------------------------------------------------------------------------------------------------
export function DonePanel({ unit }: { unit: EGSUnit }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  return (
    <Card className="overflow-hidden">
      <div className="bg-gradient-to-br from-accent-700 to-accent-900 px-6 py-10 text-center text-white">
        <div className="text-5xl" aria-hidden="true">🎉</div>
        <h2 className="mt-3 text-2xl font-bold">{t('onboarding.done.title')}</h2>
        <p className="mx-auto mt-2 max-w-lg text-accent-100">{t('onboarding.done.body')}</p>
      </div>
      <dl className="grid gap-4 px-6 py-5 text-sm sm:grid-cols-3">
        <div><dt className="text-slate-500">{t('onboarding.done.unit')}</dt><dd className="font-semibold">{unit.name}</dd></div>
        <div><dt className="text-slate-500">{t('onboarding.done.onboardedAt')}</dt><dd className="num font-semibold">{formatDateTime(unit.onboarded_at, lang)}</dd></div>
        <div><dt className="text-slate-500">{t('onboarding.done.certExpires')}</dt><dd className="num font-semibold">{formatDateTime(unit.certificate_expires_at, lang)}</dd></div>
      </dl>
      <div className="flex flex-wrap gap-2 border-t border-slate-100 bg-slate-50 px-6 py-4">
        <Link to="/keys" className="inline-flex h-10 items-center rounded-lg bg-accent-700 px-4 text-sm font-medium text-white hover:bg-accent-800">{t('onboarding.done.createKey')}</Link>
        <Link to="/docs" className="inline-flex h-10 items-center rounded-lg border border-slate-300 bg-white px-4 text-sm font-medium text-slate-700 hover:bg-slate-50">{t('onboarding.done.sendInvoice')}</Link>
        <Link to="/" className="inline-flex h-10 items-center rounded-lg px-4 text-sm font-medium text-slate-600 hover:bg-slate-100">{t('onboarding.done.dashboard')}</Link>
      </div>
    </Card>
  )
}
