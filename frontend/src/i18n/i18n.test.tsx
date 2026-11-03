import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { LanguageToggle } from '../components/layout/LanguageToggle'
import { StatusBadge } from '../components/ui/StatusBadge'
import { formatDateTime, formatMoney } from '../lib/format'
import { renderApp } from '../test/utils'
import i18n, { buildResources } from './index'

const flatten = (node: unknown, prefix = ''): string[] =>
  node && typeof node === 'object' && !Array.isArray(node)
    ? Object.entries(node).flatMap(([k, v]) => flatten(v, prefix ? `${prefix}.${k}` : k))
    : [prefix]

describe('language and direction', () => {
  beforeEach(async () => {
    await act(() => i18n.changeLanguage('ar'))
  })

  it('Arabic is the default: <html dir="rtl" lang="ar">', () => {
    expect(i18n.language).toBe('ar')
    expect(document.documentElement.dir).toBe('rtl')
    expect(document.documentElement.lang).toBe('ar')
  })

  it('the toggle switches text, direction and the saved preference, and back again', async () => {
    const user = userEvent.setup()
    renderApp(<><LanguageToggle /><StatusBadge status="reported" /></>)
    expect(screen.getByText('مُبلَّغ عنها')).toBeInTheDocument()

    await user.click(screen.getByRole('button'))
    expect(screen.getByText('Reported')).toBeInTheDocument()
    expect(document.documentElement.dir).toBe('ltr')
    expect(document.documentElement.lang).toBe('en')
    expect(localStorage.getItem('fc_lang')).toBe('en')

    await user.click(screen.getByRole('button'))
    expect(screen.getByText('مُبلَّغ عنها')).toBeInTheDocument()
    expect(document.documentElement.dir).toBe('rtl')
    expect(localStorage.getItem('fc_lang')).toBe('ar')
  })

  it('every invoice status has a label in both languages', async () => {
    for (const lang of ['ar', 'en'] as const) {
      await act(() => i18n.changeLanguage(lang))
      for (const status of ['draft', 'validated', 'signed', 'submitting', 'submitted', 'cleared', 'reported', 'rejected', 'error']) {
        expect(i18n.t(`common.status.${status}`)).not.toBe(`common.status.${status}`)
      }
    }
  })
})

describe('translation files', () => {
  const { ar, en } = buildResources()

  it('Arabic and English define exactly the same keys', () => {
    const arKeys = flatten(ar.translation).sort()
    const enKeys = flatten(en.translation).sort()
    expect(arKeys.filter((k) => !enKeys.includes(k))).toEqual([])
    expect(enKeys.filter((k) => !arKeys.includes(k))).toEqual([])
    expect(arKeys.length).toBeGreaterThan(300)
  })

  it('no value is empty and Arabic text really is Arabic', () => {
    for (const [section, content] of Object.entries(ar.translation)) {
      for (const key of flatten(content)) {
        const value = key.split('.').reduce<unknown>((n, part) => (n as Record<string, unknown>)[part], content)
        const texts = Array.isArray(value) ? (value as string[]) : [value as string]
        for (const text of texts) expect(text, `${section}.${key}`).toBeTruthy()
      }
    }
    expect(ar.translation.common).toMatchObject({ appName: expect.stringMatching(/[؀-ۿ]/) })
  })

  it('every t("...") key used in the source exists (no hardcoded or missing strings)', () => {
    const sources = import.meta.glob<string>('../**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true })
    const known = new Set(flatten(en.translation))
    // keys that are built dynamically (checked by their own tests): common.status.<s>, onboarding.checks.docs.<d>, ...
    const used = new Set<string>()
    for (const [path, code] of Object.entries(sources)) {
      if (path.includes('.test.') || path.includes('/test/')) continue
      for (const match of code.matchAll(/\bt\(\s*'([a-zA-Z0-9_.]+)'/g)) used.add(match[1])
    }
    const missing = [...used].filter((key) => !known.has(key) && ![...known].some((k) => k.startsWith(`${key}.`)))
    expect(missing).toEqual([])
    expect(used.size).toBeGreaterThan(100)
  })

  it('the pages contain no hard-coded user-facing English or Arabic text', () => {
    const sources = import.meta.glob<string>('../pages/*.tsx', { query: '?raw', import: 'default', eager: true })
    for (const [path, code] of Object.entries(sources)) {
      // text nodes between tags that are plain words, not {expressions}
      const literal = [...code.matchAll(/<[A-Za-z][^<>]*>\s*([A-Za-z؀-ۿ][A-Za-z؀-ۿ ,.:!?'-]{3,})\s*</g)].map((m) => m[1]).filter((text) => !/^(true|false|null|undefined)$/.test(text))
      expect(literal, path).toEqual([])
    }
  })
})

describe('formatting', () => {
  it('amounts are SAR with Western digits in both languages', () => {
    expect(formatMoney('1234.5', 'en').replace(/\s/g, ' ')).toBe('SAR 1,234.50')
    const arabic = formatMoney('1234.5', 'ar')
    expect(arabic).toMatch(/1,234\.50/)
    expect(arabic).not.toMatch(/[٠-٩]/)
    expect(formatMoney(null, 'ar')).toBe('—')
    expect(formatMoney('abc', 'en')).toBe('—')
  })

  it('dates use the Riyadh time zone', () => {
    expect(formatDateTime('2026-11-02T21:30:00Z', 'en')).toMatch(/3 Nov 2026.*00:30/)
    expect(formatDateTime(null, 'en')).toBe('—')
  })
})
