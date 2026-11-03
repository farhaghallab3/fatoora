/** VAT groups have "1" as the 11th digit of the 15-digit VAT number (same rule as the backend, zatca/crypto.py). */
export const isVatGroup = (vatNumber: string | null | undefined): boolean => (vatNumber ?? '').length >= 11 && (vatNumber ?? '')[10] === '1'
