export type Lang = 'ar' | 'en'

// Western digits in both languages: they match the invoice XML, the QR and the amounts clients send.
const LOCALES: Record<Lang, string> = { ar: 'ar-SA-u-nu-latn-ca-gregory', en: 'en-GB' }

const toNumber = (value: string | number | null | undefined): number | null => {
  if (value === null || value === undefined || value === '') return null
  const number = typeof value === 'string' ? Number(value) : value
  return Number.isNaN(number) ? null : number
}

export function formatMoney(value: string | number | null | undefined, lang: Lang): string {
  const number = toNumber(value)
  if (number === null) return '—'
  return new Intl.NumberFormat(LOCALES[lang], {
    style: 'currency',
    currency: 'SAR',
    currencyDisplay: lang === 'ar' ? 'symbol' : 'code',
  }).format(number)
}

export function formatNumber(value: number | string | null | undefined, lang: Lang, maximumFractionDigits = 2): string {
  const number = toNumber(value)
  if (number === null) return '—'
  return new Intl.NumberFormat(LOCALES[lang], { maximumFractionDigits }).format(number)
}

export function formatDateTime(iso: string | null | undefined, lang: Lang): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(LOCALES[lang], { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Riyadh' }).format(date)
}

export function formatDate(iso: string | null | undefined, lang: Lang): string {
  if (!iso) return '—'
  const date = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(LOCALES[lang], { dateStyle: 'medium' }).format(date)
}

export function toDateInput(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}
