import { Lightbulb } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { ZatcaMessage } from '../../api/types'
import type { Lang } from '../../lib/format'

type Item = Partial<ZatcaMessage> & { message?: string }

/** One ZATCA message: the code, the explanation in the user's language, a "how to fix" hint when we have one, and
 * (in Arabic) ZATCA's original English text in smaller grey type underneath. Unknown codes just get the generic text. */
export function ZatcaMessageText({ item, lang, className = '' }: { item: Item; lang: Lang; className?: string }) {
  const { t } = useTranslation()
  const english = item.message_en || item.message || ''
  const main = (lang === 'ar' ? item.message_ar || english : english) || ''
  const hint = lang === 'ar' ? item.hint_ar : item.hint_en
  return (
    <div className={className}>
      {item.code && <p className="ltr text-start text-xs font-semibold opacity-80">{item.code}</p>}
      <p dir="auto" className="mt-0.5">{main}</p>
      {hint && (
        <p dir="auto" data-testid="zatca-hint" className="mt-1.5 flex gap-1.5 rounded-md bg-white/60 px-2 py-1.5 text-xs font-medium">
          <Lightbulb className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          <span><span className="font-semibold">{t('common.zatcaHint')}: </span>{hint}</span>
        </p>
      )}
      {lang === 'ar' && english && english !== main && <p dir="ltr" className="mt-1 text-start text-xs text-slate-500">{english}</p>}
    </div>
  )
}
