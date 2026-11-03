import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import * as services from '../api/services'
import type { Organization } from '../api/types'
import { useAuth } from '../auth/useAuth'
import { LanguageToggle } from '../components/layout/LanguageToggle'
import { Button } from '../components/ui/Button'
import { Card, CardHeader, ErrorBanner, Notice, PageHeader, Skeleton } from '../components/ui/Card'
import { TextField } from '../components/ui/Field'
import { EnvBadge } from '../components/ui/StatusBadge'
import { useToast } from '../components/ui/toast-context'
import { errorMessage, fieldErrors } from '../lib/errors'
import type { Lang } from '../lib/format'
import * as v from '../lib/validators'

const EDITABLE = ['name', 'vat_number', 'commercial_registration_number', 'name_ar', 'industry', 'street', 'building_number', 'additional_number', 'postal_code', 'district', 'city', 'province', 'short_address'] as const
type Editable = (typeof EDITABLE)[number]

const RULES: Record<string, v.Rule> = {
  name: v.text,
  vat_number: v.vatNumber,
  commercial_registration_number: v.crn, // exactly 10 digits: ZATCA rejects anything else (BR-KSA-F-13)
  industry: v.text,
  street: v.text,
  building_number: v.buildingNumber,
  additional_number: v.additionalNumber,
  postal_code: v.postalCode,
  district: v.text,
  city: v.text,
}

export default function SettingsPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { me, organization, canWrite, reloadMe } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const org = useQuery({ queryKey: ['organization'], queryFn: services.getOrganization })
  // What the user typed on top of the saved values: the form is the saved organization plus this draft.
  const [draft, setDraft] = useState<Partial<Record<Editable, string>>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const sandbox = org.data?.environment === 'sandbox' // the VAT number can only be corrected while testing
  const form: Record<Editable, string> | null = org.data
    ? ({ ...Object.fromEntries(EDITABLE.map((k) => [k, String(org.data[k] ?? '')])), ...draft } as Record<Editable, string>)
    : null

  const save = useMutation({
    mutationFn: (body: Partial<Organization>) => services.patchOrganization(body),
    onSuccess: () => {
      toast.push(t('settings.saved'), 'success')
      setDraft({})
      void queryClient.invalidateQueries({ queryKey: ['organization'] })
      void reloadMe()
    },
    onError: (e) => {
      const fields = fieldErrors(e, lang)
      setErrors(fields)
      if (!Object.keys(fields).length) toast.push(errorMessage(e, lang, t('common.errors.network')), 'error')
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!form) return
    const found = Object.fromEntries(Object.entries(v.validate(RULES, form)).map(([k, key]) => [k, t(key)]))
    setErrors(found)
    if (!Object.keys(found).length) save.mutate(form)
  }

  if (org.isError) return <ErrorBanner>{t('settings.loadFailed')}</ErrorBanner>
  const DIGITS_ONLY: Editable[] = ['vat_number', 'commercial_registration_number', 'building_number', 'additional_number', 'postal_code']
  const set = (name: Editable) => (e: { target: { value: string } }) =>
    setDraft((d) => ({ ...d, [name]: DIGITS_ONLY.includes(name) ? e.target.value.replace(/\D/g, '') : e.target.value }))
  const field = (name: Editable, extra: { ltr?: boolean; hint?: boolean; maxLength?: number } = {}) => (
    <TextField
      key={name}
      label={t(`settings.fields.${name}`)}
      hint={extra.hint ? t(`settings.fields.${name}Hint`) : undefined}
      ltr={extra.ltr}
      maxLength={extra.maxLength}
      disabled={!canWrite}
      value={form?.[name] ?? ''}
      onChange={set(name)}
      error={errors[name]}
    />
  )

  return (
    <>
      <PageHeader title={t('settings.title')} description={t('settings.description')} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Card>
            <CardHeader title={t('settings.organization')} description={t('settings.changeNote')} />
            {!org.data || !form ? (
              <div className="space-y-3 p-5">{Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-10" />)}</div>
            ) : (
              <form onSubmit={submit} noValidate className="space-y-5 p-5">
                {!canWrite && <Notice tone="info">{t('common.viewerNotice')}</Notice>}
                <dl className="grid gap-4 rounded-lg bg-slate-50 p-4 text-sm sm:grid-cols-3">
                  {!sandbox && <div><dt className="text-xs text-slate-500">{t('settings.fields.vat_number')}</dt><dd className="num ltr font-semibold">{org.data.vat_number}</dd></div>}
                  <div><dt className="text-xs text-slate-500">{t('settings.fields.environment')}</dt><dd className="mt-0.5"><EnvBadge environment={org.data.environment} /></dd></div>
                  <p className="text-xs text-slate-500 sm:col-span-3">{t('settings.fixed')}</p>
                </dl>
                <div className="grid gap-4 sm:grid-cols-2">
                  {sandbox && field('vat_number', { ltr: true, hint: true, maxLength: 15 })}
                  {field('commercial_registration_number', { ltr: true, hint: true, maxLength: 10 })}
                  {field('name', { ltr: true })}
                  {field('name_ar')}
                  {field('industry')}
                  {field('street')}
                  {field('building_number', { ltr: true, maxLength: 4 })}
                  {field('additional_number', { ltr: true, maxLength: 4 })}
                  {field('postal_code', { ltr: true, maxLength: 5 })}
                  {field('district')}
                  {field('city')}
                  {field('province')}
                  {field('short_address', { ltr: true, hint: true, maxLength: 8 })}
                </div>
                {canWrite && <Button type="submit" loading={save.isPending}>{save.isPending ? t('common.actions.saving') : t('common.actions.save')}</Button>}
              </form>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card className="p-5">
            <h2 className="mb-3 text-base font-semibold text-slate-900">{t('settings.account.title')}</h2>
            <dl className="space-y-3 text-sm">
              <div><dt className="text-xs text-slate-500">{t('settings.account.email')}</dt><dd className="ltr text-start font-medium">{me?.user.email}</dd></div>
              <div><dt className="text-xs text-slate-500">{t('settings.account.organization')}</dt><dd className="font-medium">{organization?.name}</dd></div>
              <div><dt className="text-xs text-slate-500">{t('settings.account.role')}</dt><dd className="font-medium">{organization && t(`common.roles.${organization.role}`)}</dd></div>
            </dl>
          </Card>
          <Card className="p-5">
            <h2 className="mb-1 text-base font-semibold text-slate-900">{t('settings.language.title')}</h2>
            <p className="mb-3 text-sm text-slate-500">{t('settings.language.body')}</p>
            <LanguageToggle />
          </Card>
        </div>
      </div>
    </>
  )
}
