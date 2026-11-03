import { useState, type FormEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import * as services from '../../api/services'
import type { EGSUnit } from '../../api/types'
import { Button } from '../../components/ui/Button'
import { Notice } from '../../components/ui/Card'
import { TextField } from '../../components/ui/Field'
import { useToast } from '../../components/ui/toast-context'
import { errorMessage, fieldErrors } from '../../lib/errors'
import type { Lang } from '../../lib/format'
import * as v from '../../lib/validators'

/** The member TIN input, with the explanation of what a VAT group is. Shown only for VAT-group organizations. */
export function VatGroupTinField({ value, onChange, error, className }: { value: string; onChange: (value: string) => void; error?: string; className?: string }) {
  const { t } = useTranslation()
  return (
    <div className={className}>
      <TextField
        label={t('onboarding.vatGroup.label')}
        hint={t('onboarding.vatGroup.hint')}
        ltr
        inputMode="numeric"
        maxLength={10}
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, ''))}
        error={error}
        aria-describedby="vat-group-help"
      />
      <p id="vat-group-help" className="mt-2 text-xs leading-relaxed text-slate-500">{t('onboarding.vatGroup.help')}</p>
    </div>
  )
}

/** Inline fix for a unit that has no member TIN yet: enter it, save it to the unit, carry on (no dead-end error). */
export function VatGroupTinFix({ unit, onSaved, canWrite, explain = true }: { unit: EGSUnit; onSaved: () => void; canWrite: boolean; explain?: boolean }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const toast = useToast()
  const [tin, setTin] = useState(unit.vat_group_member_tin ?? '')
  const [error, setError] = useState('')
  const save = useMutation({
    mutationFn: () => services.updateUnit(unit.id, { vat_group_member_tin: tin.trim() }),
    onSuccess: () => {
      toast.push(t('onboarding.vatGroup.saved'), 'success')
      onSaved()
    },
    onError: (e) => setError(fieldErrors(e, lang).vat_group_member_tin ?? errorMessage(e, lang, t('common.errors.network'))),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const problem = v.tin(tin)
    setError(problem ? t(problem) : '')
    if (!problem) save.mutate()
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3" data-testid="vat-group-fix">
      {explain && (
        <Notice tone="warning">
          <p className="font-semibold">{t('onboarding.vatGroup.fixTitle')}</p>
          <p className="mt-1">{t('onboarding.vatGroup.fixBody')}</p>
        </Notice>
      )}
      <VatGroupTinField value={tin} onChange={setTin} error={error} className="max-w-sm" />
      <Button type="submit" loading={save.isPending} disabled={!canWrite}>{t('onboarding.vatGroup.save')}</Button>
    </form>
  )
}
