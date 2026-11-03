import { useTranslation } from 'react-i18next'
import type { Environment, InvoiceStatus } from '../../api/types'
import { STATUS_STYLES } from './status-styles'

export function StatusBadge({ status }: { status: InvoiceStatus }) {
  const { t } = useTranslation()
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.draft
  return (
    <span data-status={status} className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${style.badge}`}>
      <span className={`size-1.5 rounded-full ${style.dot}`} />
      {t(`common.status.${status}`)}
    </span>
  )
}

const ENV_STYLES: Record<Environment, string> = {
  sandbox: 'bg-amber-100 text-amber-900 ring-amber-300',
  simulation: 'bg-sky-100 text-sky-900 ring-sky-300',
  production: 'bg-slate-900 text-white ring-slate-900',
}

export function EnvBadge({ environment }: { environment: Environment }) {
  const { t } = useTranslation()
  return (
    <span
      data-testid="env-badge"
      data-env={environment}
      title={t('common.env.hint')}
      className={`inline-flex items-center rounded-md px-2 py-1 text-xs font-semibold ring-1 ring-inset ${ENV_STYLES[environment]}`}
    >
      {t(`common.env.${environment}`)}
    </span>
  )
}
