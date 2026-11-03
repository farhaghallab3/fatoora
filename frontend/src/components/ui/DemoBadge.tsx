import { useTranslation } from 'react-i18next'

/** Marks an invoice created with "Send test invoice". */
export function DemoBadge() {
  const { t } = useTranslation()
  return (
    <span data-testid="demo-badge" className="inline-flex shrink-0 items-center rounded-md bg-violet-100 px-1.5 py-0.5 text-[11px] font-semibold text-violet-800 ring-1 ring-inset ring-violet-300">
      {t('invoices.demo.badge')}
    </span>
  )
}
