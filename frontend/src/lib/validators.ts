// The same rules as the backend (core/validators.py). Each validator returns an i18n key, or null when valid.
export type Rule = (value: string) => string | null

const digits =
  (pattern: RegExp, key: string): Rule =>
  (v) =>
    !v.trim() ? 'common.validation.required' : pattern.test(v.trim()) ? null : key

export const vatNumber = digits(/^3\d{13}3$/, 'common.validation.vat') // 15 digits, starts and ends with 3
export const crn = digits(/^\d{10}$/, 'common.validation.crn') // commercial registration number: 10 digits
export const buildingNumber = digits(/^\d{4}$/, 'common.validation.building')
export const additionalNumber: Rule = (v) => (!v.trim() ? null : /^\d{4}$/.test(v.trim()) ? null : 'common.validation.additional') // optional
export const postalCode = digits(/^\d{5}$/, 'common.validation.postal')
export const email: Rule = (v) =>
  !v.trim() ? 'common.validation.required' : /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.trim()) ? null : 'common.validation.email'
export const password: Rule = (v) => (!v ? 'common.validation.required' : v.length < 8 ? 'common.validation.password' : null)
export const tin = digits(/^\d{10}$/, 'common.validation.tin') // VAT group member TIN: 10 digits
export const otp = digits(/^\d{6}$/, 'common.validation.otp')
export const text: Rule = (v) => (v.trim() ? null : 'common.validation.required')
export const optional: Rule = () => null

export function validate(rules: Record<string, Rule>, values: Record<string, string>): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const [field, rule] of Object.entries(rules)) {
    const message = rule(values[field] ?? '')
    if (message) errors[field] = message
  }
  return errors
}
