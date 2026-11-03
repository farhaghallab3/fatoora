import type { Billing, Plan } from '../api/types'
import type { Lang } from './format'

/** Usage level that starts to warn (the backend fires the `usage.threshold` webhook at the same points). */
export const WARN_PERCENT = 80

/** Digits only: "+966 50-000 0000" -> "966500000000". Empty when the number is missing. */
export const whatsappDigits = (raw: string): string => raw.replace(/\D/g, '')

/** wa.me link with the message already filled in. Returns null when no sales number is configured. */
export function whatsappLink(number: string, message: string): string | null {
  const digits = whatsappDigits(number)
  return digits ? `https://wa.me/${digits}?text=${encodeURIComponent(message)}` : null
}

export const planName = (plan: Pick<Plan, 'name_ar' | 'name_en'>, lang: Lang): string => (lang === 'ar' ? plan.name_ar : plan.name_en)

export const isPaid = (plan: Pick<Plan, 'price_sar_monthly'>): boolean => Number(plan.price_sar_monthly) > 0

export type UsageLevel = 'ok' | 'warn' | 'full'

export function usageLevel(usage: Pick<Billing['usage'], 'signed' | 'quota'>): UsageLevel {
  if (usage.quota > 0 && usage.signed >= usage.quota) return 'full'
  return usage.quota > 0 && (usage.signed * 100) / usage.quota >= WARN_PERCENT ? 'warn' : 'ok'
}
