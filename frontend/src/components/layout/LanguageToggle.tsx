import { useTranslation } from 'react-i18next'
import { Languages } from 'lucide-react'

export function LanguageToggle({ className = '' }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const next = i18n.language === 'ar' ? 'en' : 'ar'
  return (
    <button
      type="button"
      onClick={() => void i18n.changeLanguage(next)}
      aria-label={t('common.lang.label')}
      className={`inline-flex h-9 shrink-0 items-center whitespace-nowrap gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 ${className}`}
    >
      <Languages className="size-4" />
      {t('common.lang.switchTo')}
    </button>
  )
}
