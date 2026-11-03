import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useAuth } from '../auth/useAuth'
import type { Environment, OrganizationInput } from '../api/types'
import { Button } from '../components/ui/Button'
import { Card, ErrorBanner } from '../components/ui/Card'
import { SelectField, TextField } from '../components/ui/Field'
import { AuthShell } from '../components/layout/AuthShell'
import { errorMessage, fieldErrors } from '../lib/errors'
import type { Lang } from '../lib/format'
import * as v from '../lib/validators'

const initial = {
  email: '',
  password: '',
  first_name: '',
  last_name: '',
  name: '',
  name_ar: '',
  vat_number: '',
  commercial_registration_number: '',
  street: '',
  building_number: '',
  additional_number: '',
  postal_code: '',
  district: '',
  city: '',
  province: '',
  industry: 'Retail',
  environment: 'sandbox' as Environment,
}
type Form = typeof initial

// The same rules as the backend. additional_number is optional there but required by ZATCA's SDK rules, so we ask for it.
const RULES: Record<string, v.Rule> = {
  email: v.email,
  password: v.password,
  name: v.text,
  vat_number: v.vatNumber,
  commercial_registration_number: v.crn,
  street: v.text,
  building_number: v.buildingNumber,
  additional_number: (value) => (value.trim() ? v.additionalNumber(value) : 'validation.required'),
  postal_code: v.postalCode,
  district: v.text,
  city: v.text,
  province: v.text,
  industry: v.text,
}

// Backend field path -> form field (organization fields come back as "organization.<field>").
const backendKey = (path: string) => path.replace(/^organization\./, '')

export default function RegisterPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState<Form>(initial)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)

  // VAT number, CRN and the address numbers are digits only (pasting "1010 010 000" or Arabic digits must not slip through).
  const DIGITS_ONLY: (keyof Form)[] = ['vat_number', 'commercial_registration_number', 'building_number', 'additional_number', 'postal_code']
  const set = (name: keyof Form) => (event: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [name]: DIGITS_ONLY.includes(name) ? event.target.value.replace(/\D/g, '') : event.target.value }))
  const err = (name: string) => errors[name]

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setFailure('')
    const found = Object.fromEntries(Object.entries(v.validate(RULES, form as unknown as Record<string, string>)).map(([k, key]) => [k, t(key)]))
    setErrors(found)
    if (Object.keys(found).length) {
      setFailure(t('auth.register.fixErrors'))
      return
    }
    const organization: OrganizationInput = {
      name: form.name.trim(),
      name_ar: form.name_ar.trim(),
      vat_number: form.vat_number.trim(),
      commercial_registration_number: form.commercial_registration_number.trim(),
      street: form.street.trim(),
      building_number: form.building_number.trim(),
      additional_number: form.additional_number.trim(),
      postal_code: form.postal_code.trim(),
      district: form.district.trim(),
      city: form.city.trim(),
      province: form.province.trim(),
      industry: form.industry.trim(),
      environment: form.environment,
      short_address: '',
    }
    setBusy(true)
    try {
      await register({ email: form.email.trim(), password: form.password, first_name: form.first_name.trim(), last_name: form.last_name.trim(), organization })
      navigate('/onboarding', { replace: true })
    } catch (e) {
      const fields = fieldErrors(e, lang)
      const mapped: Record<string, string> = {}
      for (const [path, message] of Object.entries(fields)) mapped[backendKey(path)] = message
      setErrors(mapped)
      setFailure(Object.keys(mapped).length ? t('auth.register.fixErrors') : errorMessage(e, lang, t('common.errors.network')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell wide>
      <h1 className="text-2xl font-bold text-slate-900">{t('auth.register.title')}</h1>
      <p className="mt-1 text-sm text-slate-500">{t('auth.register.subtitle')}</p>
      <form onSubmit={submit} noValidate className="mt-6 space-y-6">
        {failure && <ErrorBanner>{failure}</ErrorBanner>}

        <Card className="p-5">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">{t('auth.register.account')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label={t('auth.register.email')} type="email" ltr autoComplete="email" value={form.email} onChange={set('email')} error={err('email')} />
            <TextField label={t('auth.register.password')} type="password" ltr autoComplete="new-password" hint={t('auth.register.passwordHint')} value={form.password} onChange={set('password')} error={err('password')} />
            <TextField label={t('auth.register.firstName')} value={form.first_name} onChange={set('first_name')} error={err('first_name')} />
            <TextField label={t('auth.register.lastName')} value={form.last_name} onChange={set('last_name')} error={err('last_name')} />
          </div>
        </Card>

        <Card className="p-5">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">{t('auth.register.organization')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label={t('auth.register.name')} ltr value={form.name} onChange={set('name')} error={err('name')} />
            <TextField label={t('auth.register.nameAr')} value={form.name_ar} onChange={set('name_ar')} error={err('name_ar')} />
            <TextField label={t('auth.register.vat')} ltr inputMode="numeric" maxLength={15} hint={t('auth.register.vatHint')} value={form.vat_number} onChange={set('vat_number')} error={err('vat_number')} />
            <TextField label={t('auth.register.crn')} ltr inputMode="numeric" maxLength={10} hint={t('auth.register.crnHint')} value={form.commercial_registration_number} onChange={set('commercial_registration_number')} error={err('commercial_registration_number')} />
            <TextField label={t('auth.register.industry')} value={form.industry} onChange={set('industry')} error={err('industry')} />
            <SelectField label={t('auth.register.environment')} hint={t('auth.register.environmentHint')} value={form.environment} onChange={set('environment')}>
              <option value="sandbox">{t('common.env.sandbox')}</option>
              <option value="simulation">{t('common.env.simulation')}</option>
            </SelectField>
          </div>
        </Card>

        <Card className="p-5">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">{t('auth.register.address')}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label={t('auth.register.street')} className="sm:col-span-2" value={form.street} onChange={set('street')} error={err('street')} />
            <TextField label={t('auth.register.building')} ltr inputMode="numeric" maxLength={4} hint={t('auth.register.buildingHint')} value={form.building_number} onChange={set('building_number')} error={err('building_number')} />
            <TextField label={t('auth.register.additional')} ltr inputMode="numeric" maxLength={4} hint={t('auth.register.additionalHint')} value={form.additional_number} onChange={set('additional_number')} error={err('additional_number')} />
            <TextField label={t('auth.register.postal')} ltr inputMode="numeric" maxLength={5} hint={t('auth.register.postalHint')} value={form.postal_code} onChange={set('postal_code')} error={err('postal_code')} />
            <TextField label={t('auth.register.district')} value={form.district} onChange={set('district')} error={err('district')} />
            <TextField label={t('auth.register.city')} value={form.city} onChange={set('city')} error={err('city')} />
            <TextField label={t('auth.register.province')} value={form.province} onChange={set('province')} error={err('province')} />
          </div>
        </Card>

        <Button type="submit" loading={busy} className="w-full">
          {busy ? t('auth.register.submitting') : t('auth.register.submit')}
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-slate-600">
        {t('auth.register.haveAccount')}{' '}
        <Link to="/login" className="font-semibold text-accent-700 hover:underline">
          {t('auth.register.loginLink')}
        </Link>
      </p>
    </AuthShell>
  )
}
