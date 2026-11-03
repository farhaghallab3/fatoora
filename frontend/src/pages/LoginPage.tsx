import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useAuth } from '../auth/useAuth'
import { Button } from '../components/ui/Button'
import { ErrorBanner } from '../components/ui/Card'
import { TextField } from '../components/ui/Field'
import { AuthShell } from '../components/layout/AuthShell'
import { errorMessage } from '../lib/errors'
import type { Lang } from '../lib/format'
import * as v from '../lib/validators'

export default function LoginPage() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [form, setForm] = useState({ email: '', password: '' })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setFailure('')
    const found = v.validate({ email: v.email, password: v.text }, form)
    setErrors(found)
    if (Object.keys(found).length) return
    setBusy(true)
    try {
      await login(form.email.trim(), form.password)
      navigate((location.state as { from?: string } | null)?.from ?? '/', { replace: true })
    } catch (err) {
      setFailure(errorMessage(err, lang, t('common.errors.network')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell>
      <h1 className="text-2xl font-bold text-slate-900">{t('auth.login.title')}</h1>
      <p className="mt-1 text-sm text-slate-500">{t('auth.login.subtitle')}</p>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        {failure && <ErrorBanner>{failure}</ErrorBanner>}
        <TextField
          label={t('auth.login.email')}
          type="email"
          ltr
          autoComplete="email"
          value={form.email}
          error={errors.email && t(errors.email)}
          onChange={(e) => setForm({ ...form, email: e.target.value })}
        />
        <TextField
          label={t('auth.login.password')}
          type="password"
          ltr
          autoComplete="current-password"
          value={form.password}
          error={errors.password && t(errors.password)}
          onChange={(e) => setForm({ ...form, password: e.target.value })}
        />
        <Button type="submit" loading={busy} className="w-full">
          {busy ? t('auth.login.submitting') : t('auth.login.submit')}
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-slate-600">
        {t('auth.login.noAccount')}{' '}
        <Link to="/register" className="font-semibold text-accent-700 hover:underline">
          {t('auth.login.registerLink')}
        </Link>
      </p>
    </AuthShell>
  )
}
