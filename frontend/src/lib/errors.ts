import { isAxiosError } from 'axios'
import type { Lang } from './format'

/** The backend error shape: every error carries English and Arabic text (core/errors.py). */
export interface BilingualError {
  code: string
  message_en: string
  message_ar: string
}

export interface ApiErrorBody extends Partial<BilingualError> {
  errors?: unknown
  zatca?: { status_code?: number | null; code?: string; message?: string }
  results?: unknown
}

export const pick = (e: Partial<BilingualError> | undefined | null, lang: Lang): string =>
  e ? (lang === 'ar' ? e.message_ar || e.message_en : e.message_en || e.message_ar) || '' : ''

export function errorBody(err: unknown): ApiErrorBody | undefined {
  return isAxiosError(err) ? (err.response?.data as ApiErrorBody | undefined) : undefined
}

export function errorStatus(err: unknown): number | undefined {
  return isAxiosError(err) ? err.response?.status : undefined
}

export const isNetworkError = (err: unknown): boolean => isAxiosError(err) && !err.response

const isBilingual = (v: unknown): v is BilingualError =>
  typeof v === 'object' && v !== null && 'message_en' in v && 'message_ar' in v

/** Flatten the (nested) `errors` object into {"organization.vat_number": "message in the current language"}. */
export function fieldErrors(err: unknown, lang: Lang): Record<string, string> {
  const out: Record<string, string> = {}
  const walk = (node: unknown, path: string) => {
    if (isBilingual(node)) {
      if (!out[path]) out[path] = pick(node, lang)
    } else if (Array.isArray(node)) {
      node.forEach((item, index) =>
        isBilingual(item) || typeof item === 'string' ? walk(item, path) : walk(item, `${path}.${index}`),
      )
    } else if (typeof node === 'string') {
      if (!out[path]) out[path] = node
    } else if (node && typeof node === 'object') {
      for (const [key, value] of Object.entries(node)) walk(value, path ? `${path}.${key}` : key)
    }
  }
  walk(errorBody(err)?.errors, '')
  delete out['']
  return out
}

/** One readable message for toasts and banners: the backend text in the current language, else the fallback. */
export function errorMessage(err: unknown, lang: Lang, fallback: string): string {
  if (isNetworkError(err)) return fallback
  return pick(errorBody(err) as Partial<BilingualError> | undefined, lang) || fallback
}
