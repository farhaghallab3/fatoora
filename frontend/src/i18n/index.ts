import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { langStore } from '../lib/storage'
import type { Lang } from '../lib/format'

type Tree = Record<string, unknown>

// src/i18n/locales/<lang>/<section>.json  ->  t('<section>.<key>')
const modules = import.meta.glob<Tree>('./locales/*/*.json', { eager: true, import: 'default' })

export function buildResources(): Record<Lang, { translation: Tree }> {
  const resources: Record<Lang, { translation: Tree }> = { ar: { translation: {} }, en: { translation: {} } }
  for (const [path, content] of Object.entries(modules)) {
    const match = /\.\/locales\/(ar|en)\/(.+)\.json$/.exec(path)
    if (match) resources[match[1] as Lang].translation[match[2]] = content
  }
  return resources
}

export const SUPPORTED: Lang[] = ['ar', 'en']
export const isLang = (value: unknown): value is Lang => value === 'ar' || value === 'en'

/** Keep <html lang dir> in sync: the whole UI is laid out with logical (start / end) properties. */
export function applyDocumentLanguage(lang: Lang) {
  document.documentElement.lang = lang
  document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr'
}

const stored = langStore.get()
const initial: Lang = isLang(stored) ? stored : 'ar'

void i18n.use(initReactI18next).init({
  resources: buildResources(),
  lng: initial,
  fallbackLng: 'ar',
  interpolation: { escapeValue: false },
  returnNull: false,
})
applyDocumentLanguage(initial)

i18n.on('languageChanged', (lng) => {
  if (isLang(lng)) {
    langStore.set(lng)
    applyDocumentLanguage(lng)
  }
})

export default i18n
