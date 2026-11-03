import { useTranslation } from 'react-i18next'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from './Button'

interface Props {
  page: number
  count: number
  pageSize?: number
  onPage: (page: number) => void
}

export function Pagination({ page, count, pageSize = 50, onPage }: Props) {
  const { t, i18n } = useTranslation()
  const pages = Math.max(1, Math.ceil(count / pageSize))
  const rtl = i18n.dir() === 'rtl'
  // In RTL "previous" points to the right: lucide chevrons do not flip by themselves.
  const Prev = rtl ? ChevronRight : ChevronLeft
  const Next = rtl ? ChevronLeft : ChevronRight
  return (
    <nav aria-label="pagination" className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-4 py-3 text-sm text-slate-600">
      <span className="num">{t('common.pagination.total', { count })}</span>
      <div className="flex items-center gap-2">
        <Button variant="secondary" size="sm" icon={<Prev className="size-4" />} disabled={page <= 1} onClick={() => onPage(page - 1)}>
          {t('common.pagination.previous')}
        </Button>
        <span className="num px-1">{t('common.pagination.page', { page, pages })}</span>
        <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          {t('common.pagination.next')}
          <Next className="size-4" />
        </Button>
      </div>
    </nav>
  )
}
