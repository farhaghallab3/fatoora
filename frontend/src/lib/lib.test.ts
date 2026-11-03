import { AxiosError } from 'axios'
import { describe, expect, it } from 'vitest'
import { csharpSample, curlSample, phpSample, pythonSample, sampleInvoice, toPhp } from '../features/docs/snippets'
import { errorMessage, fieldErrors } from './errors'
import * as v from './validators'

describe('validators match the backend rules', () => {
  it.each([
    ['300000000000003', null],
    ['399999999900003', null],
    ['30000000000003', 'common.validation.vat'], // 14 digits
    ['400000000000003', 'common.validation.vat'], // must start with 3
    ['300000000000004', 'common.validation.vat'], // must end with 3
    ['30000000000000a', 'common.validation.vat'],
    ['', 'common.validation.required'],
  ])('VAT %s', (value, expected) => expect(v.vatNumber(value)).toBe(expected))

  it('CRN 10 digits, building 4, postal 5, additional number 4 (optional)', () => {
    expect(v.crn('1010010000')).toBeNull()
    expect(v.crn('101001000')).toBe('common.validation.crn')
    expect(v.buildingNumber('1234')).toBeNull()
    expect(v.buildingNumber('123')).toBe('common.validation.building')
    expect(v.postalCode('12345')).toBeNull()
    expect(v.postalCode('1234')).toBe('common.validation.postal')
    expect(v.additionalNumber('')).toBeNull()
    expect(v.additionalNumber('5678')).toBeNull()
    expect(v.additionalNumber('56')).toBe('common.validation.additional')
  })

  it('email, password and OTP', () => {
    expect(v.email('a@b.sa')).toBeNull()
    expect(v.email('nope')).toBe('common.validation.email')
    expect(v.password('1234567')).toBe('common.validation.password')
    expect(v.password('12345678')).toBeNull()
    expect(v.otp('123456')).toBeNull()
    expect(v.otp('12345')).toBe('common.validation.otp')
  })

  it('validate() collects every failing field', () => {
    expect(v.validate({ vat: v.vatNumber, name: v.text }, { vat: '1', name: ' ' })).toEqual({ vat: 'common.validation.vat', name: 'common.validation.required' })
  })
})

const apiError = (data: unknown, status = 400) =>
  new AxiosError('x', 'ERR', undefined, {}, { status, statusText: '', headers: {}, config: {} as never, data })

describe('backend error parsing', () => {
  const vatError = { code: 'invalid_vat_number', message_en: 'VAT number must be 15 digits.', message_ar: 'الرقم الضريبي يجب أن يكون 15 رقماً.' }
  const body = { code: 'validation_error', message_en: 'Invalid data.', message_ar: 'بيانات غير صالحة.', errors: { email: [{ code: 'email_taken', message_en: 'Email taken', message_ar: 'البريد مستخدم' }], organization: { vat_number: [vatError] } } }

  it('flattens nested field errors in the current language', () => {
    expect(fieldErrors(apiError(body), 'ar')).toEqual({ email: 'البريد مستخدم', 'organization.vat_number': 'الرقم الضريبي يجب أن يكون 15 رقماً.' })
    expect(fieldErrors(apiError(body), 'en')['organization.vat_number']).toBe('VAT number must be 15 digits.')
  })

  it('handles list errors (lines.0.name) and plain strings', () => {
    const lines = { errors: { lines: { 0: { name: [vatError] } }, other: ['plain text'] } }
    expect(fieldErrors(apiError(lines), 'en')).toEqual({ 'lines.0.name': 'VAT number must be 15 digits.', other: 'plain text' })
  })

  it('picks the top-level message by language, with a fallback for network failures', () => {
    expect(errorMessage(apiError(body), 'ar', 'fallback')).toBe('بيانات غير صالحة.')
    expect(errorMessage(apiError(body), 'en', 'fallback')).toBe('Invalid data.')
    expect(errorMessage(new AxiosError('Network Error'), 'en', 'offline')).toBe('offline')
    expect(errorMessage(new Error('boom'), 'en', 'fallback')).toBe('fallback')
  })
})

describe('developer-docs code samples', () => {
  const invoice = sampleInvoice('2026-11-03')

  it('every sample targets the user base URL and key (trailing slash trimmed)', () => {
    for (const code of [curlSample, phpSample, csharpSample, pythonSample].map((fn) => fn('https://api.acme.sa/', 'fc_test_KEY', invoice))) {
      expect(code).toContain('https://api.acme.sa')
      expect(code).not.toContain('https://api.acme.sa//')
      expect(code).toContain('Api-Key fc_test_KEY')
      expect(code).toContain('/api/v1/invoices/')
      expect(code).toContain('POS-1001')
    }
  })

  it('the PHP array is valid-looking short syntax with escaped quotes', () => {
    expect(toPhp({ name: "O'Brien", n: 2, list: [{ a: 'b' }] })).toBe("[\n    'name' => 'O\\'Brien',\n    'n' => 2,\n    'list' => [\n        [\n            'a' => 'b',\n        ],\n    ],\n]")
  })
})
