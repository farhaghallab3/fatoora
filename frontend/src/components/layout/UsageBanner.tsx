import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import * as services from '../../api/services'
import { usageLevel } from '../../lib/billing'
import { formatNumber, type Lang } from '../../lib/format'
import { Notice } from '../ui/Card'

/** Shown above every page once the month's invoice quota is 80 % used (and again, stronger, at 100 %). */
export function UsageBanner() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const billing = useQuery({ queryKey: ['billing'], queryFn: services.getBilling, staleTime: 60_000 })
  if (!billing.data) return null
  const { usage } = billing.data
  const level = usageLevel(usage)
  if (level === 'ok') return null
  return (
    <Notice tone="warning" className="mb-5 flex flex-wrap items-center justify-between gap-2" >
      <span role="status">
        {level === 'full'
          ? t('billing.banner.full', { quota: formatNumber(usage.quota, lang, 0) })
          : t('billing.banner.warn', { percent: usage.percent, used: formatNumber(usage.signed, lang, 0), quota: formatNumber(usage.quota, lang, 0) })}
      </span>
      <Link to="/billing" className="font-semibold underline">
        {t('billing.banner.cta')}
      </Link>
    </Notice>
  )
}
