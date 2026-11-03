import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Trash2 } from 'lucide-react'
import * as services from '../../api/services'
import type { InvoiceType } from '../../api/types'
import { useAuth } from '../../auth/useAuth'
import { Button } from '../../components/ui/Button'
import { Notice } from '../../components/ui/Card'
import { SelectField, TextField } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { useToast } from '../../components/ui/toast-context'
import { sampleBuyer, sampleLines, usableUnits, type DemoBuyer, type DemoLine } from '../../lib/demo'
import { errorMessage, fieldErrors, pick } from '../../lib/errors'
import type { Lang } from '../../lib/format'
import * as v from '../../lib/validators'

const MAX_LINES = 10
const BUYER_FIELDS: { name: keyof DemoBuyer; ltr?: boolean; maxLength?: number; digits?: boolean }[] = [
  { name: 'name' },
  { name: 'vat_number', ltr: true, maxLength: 15, digits: true },
  { name: 'street' },
  { name: 'building_number', ltr: true, maxLength: 4, digits: true },
  { name: 'additional_number', ltr: true, maxLength: 4, digits: true },
  { name: 'district' },
  { name: 'city' },
  { name: 'province' },
  { name: 'postal_code', ltr: true, maxLength: 5, digits: true },
]
const BUYER_RULES: Record<keyof DemoBuyer, v.Rule> = {
  name: v.text, vat_number: v.vatNumber, street: v.text, building_number: v.buildingNumber, additional_number: (x) => (x.trim() ? v.additionalNumber(x) : 'common.validation.required'),
  district: v.text, city: v.text, province: v.text, postal_code: v.postalCode,
}

const positive = (value: string) => Number(value) > 0
const nonNegative = (value: string) => value.trim() !== '' && Number(value) >= 0

/** "Send test invoice": builds a sample invoice (editable) and sends it through the normal API path. Sandbox / simulation only. */
export function DemoInvoiceModal({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { organization } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const units = useQuery({ queryKey: ['units'], queryFn: services.listUnits })

  const [type, setType] = useState<InvoiceType>('simplified')
  const [chosenUnit, setChosenUnit] = useState('')
  const [lines, setLines] = useState<DemoLine[]>(sampleLines)
  const [buyer, setBuyer] = useState<DemoBuyer>(() => sampleBuyer(organization?.vat_number ?? ''))
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [nextKey, setNextKey] = useState(3)

  const usable = usableUnits(units.data ?? [], type)
  // Preselected when there is only one choice; otherwise the user picks.
  const unitId = usable.some((u) => String(u.id) === chosenUnit) ? chosenUnit : usable.length === 1 ? String(usable[0].id) : ''

  const send = useMutation({
    mutationFn: () =>
      services.sendDemoInvoice({
        invoice_type: type,
        egs_unit_id: Number(unitId),
        lines: lines.map((l) => ({ name: l.name.trim(), quantity: l.quantity, unit_price: l.unit_price, tax_category: 'S' as const })),
        ...(type === 'standard' ? { buyer: { ...buyer, country_code: 'SA' } } : {}),
      }),
    onSuccess: (invoice) => {
      void queryClient.invalidateQueries({ queryKey: ['invoices'] })
      void queryClient.invalidateQueries({ queryKey: ['stats'] })
      void queryClient.invalidateQueries({ queryKey: ['billing'] })
      if (invoice.signing_error) toast.push(pick(invoice.signing_error, lang) || t('invoices.demo.signingFailed'), 'error')
      else toast.push(t('invoices.demo.sent'), 'success')
      onClose()
      navigate(`/invoices/${invoice.uuid}`) // watch the timeline go to reported / cleared
    },
    onError: (e) => {
      const fields = fieldErrors(e, lang)
      setErrors(Object.keys(fields).length ? { form: Object.values(fields)[0] } : { form: errorMessage(e, lang, t('common.errors.network')) })
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const found: Record<string, string> = {}
    if (!unitId) found.unit = t('invoices.demo.unitRequired')
    lines.forEach((l, i) => {
      if (!l.name.trim()) found[`name-${i}`] = t('common.validation.required')
      if (!positive(l.quantity)) found[`qty-${i}`] = t('invoices.demo.qtyInvalid')
      if (!nonNegative(l.unit_price)) found[`price-${i}`] = t('invoices.demo.priceInvalid')
    })
    if (type === 'standard') {
      for (const { name } of BUYER_FIELDS) {
        const problem = BUYER_RULES[name](buyer[name])
        if (problem) found[`buyer-${name}`] = t(problem)
      }
    }
    setErrors(found)
    if (!Object.keys(found).length) send.mutate()
  }

  const setLine = (key: number, patch: Partial<DemoLine>) => setLines((all) => all.map((l) => (l.key === key ? { ...l, ...patch } : l)))
  const noUnits = units.isSuccess && usable.length === 0

  return (
    <Modal
      title={t('invoices.demo.title')}
      size="lg"
      onClose={onClose}
      dismissible={!send.isPending}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={send.isPending}>{t('common.actions.cancel')}</Button>
          <Button type="submit" form="demo-invoice-form" loading={send.isPending} disabled={noUnits}>{t('invoices.demo.submit')}</Button>
        </>
      }
    >
      <form id="demo-invoice-form" onSubmit={submit} noValidate className="space-y-4">
        <p className="text-sm text-slate-600">{t('invoices.demo.intro')}</p>
        {noUnits && (
          <Notice tone="warning">
            {t('invoices.demo.noUnit')}{' '}
            <Link to="/onboarding" onClick={onClose} className="font-semibold underline">{t('invoices.demo.goOnboarding')}</Link>
          </Notice>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <SelectField label={t('invoices.demo.type')} value={type} onChange={(e) => setType(e.target.value as InvoiceType)}>
            <option value="simplified">{t('invoices.demo.simplified')}</option>
            <option value="standard">{t('invoices.demo.standard')}</option>
          </SelectField>
          <SelectField label={t('invoices.demo.unit')} value={unitId} onChange={(e) => setChosenUnit(e.target.value)} error={errors.unit} disabled={noUnits}>
            <option value="">{t('invoices.demo.chooseUnit')}</option>
            {usable.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </SelectField>
        </div>

        <fieldset className="space-y-3">
          <legend className="mb-1 text-sm font-semibold text-slate-800">{t('invoices.demo.lines')}</legend>
          {lines.map((line, i) => (
            <div key={line.key} data-testid="demo-line" className="rounded-lg border border-slate-200 p-3">
              <TextField label={t('invoices.demo.itemName')} value={line.name} onChange={(e) => setLine(line.key, { name: e.target.value })} error={errors[`name-${i}`]} />
              <div className="mt-3 grid grid-cols-[1fr_1fr_auto] items-start gap-3">
                <TextField label={t('invoices.demo.qty')} ltr inputMode="decimal" value={line.quantity} onChange={(e) => setLine(line.key, { quantity: e.target.value.replace(/[^\d.]/g, '') })} error={errors[`qty-${i}`]} />
                <TextField label={t('invoices.demo.price')} ltr inputMode="decimal" value={line.unit_price} onChange={(e) => setLine(line.key, { unit_price: e.target.value.replace(/[^\d.]/g, '') })} error={errors[`price-${i}`]} />
                <Button variant="ghost" size="sm" className="mt-6" aria-label={t('invoices.demo.removeLine')} disabled={lines.length === 1} onClick={() => setLines((all) => all.filter((l) => l.key !== line.key))}>
                  <Trash2 className="size-4" />
                </Button>
              </div>
            </div>
          ))}
          {lines.length < MAX_LINES && (
            <Button variant="secondary" size="sm" icon={<Plus className="size-4" />} onClick={() => { setLines((all) => [...all, { key: nextKey, name: '', quantity: '1', unit_price: '' }]); setNextKey((k) => k + 1) }}>
              {t('invoices.demo.addLine')}
            </Button>
          )}
          <p className="text-xs text-slate-500">{t('invoices.demo.vatNote')}</p>
        </fieldset>

        {type === 'standard' && (
          <fieldset data-testid="demo-buyer" className="space-y-3">
            <legend className="mb-1 text-sm font-semibold text-slate-800">{t('invoices.demo.buyer')}</legend>
            <p className="text-xs text-slate-500">{t('invoices.demo.buyerNote')}</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {BUYER_FIELDS.map(({ name, ltr, maxLength, digits }) => (
                <TextField
                  key={name}
                  label={t(`invoices.demo.buyerFields.${name}`)}
                  ltr={ltr}
                  maxLength={maxLength}
                  inputMode={digits ? 'numeric' : undefined}
                  value={buyer[name]}
                  onChange={(e) => setBuyer((b) => ({ ...b, [name]: digits ? e.target.value.replace(/\D/g, '') : e.target.value }))}
                  error={errors[`buyer-${name}`]}
                />
              ))}
            </div>
          </fieldset>
        )}
        {errors.form && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{errors.form}</p>}
      </form>
    </Modal>
  )
}
