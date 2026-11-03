import type { EGSUnit, Environment, InvoiceType } from '../api/types'

/** "Send test invoice" exists for demos and testing only: never in production. */
export const DEMO_ENVIRONMENTS: Environment[] = ['sandbox', 'simulation']
export const canSendDemo = (org: { environment: Environment } | null | undefined, canWrite: boolean): boolean =>
  canWrite && !!org && DEMO_ENVIRONMENTS.includes(org.environment)

export interface DemoLine {
  key: number
  name: string
  quantity: string
  unit_price: string
}
export interface DemoBuyer {
  name: string
  vat_number: string
  street: string
  building_number: string
  additional_number: string
  district: string
  city: string
  province: string
  postal_code: string
}

export const sampleLines = (): DemoLine[] => [
  { key: 1, name: 'قهوة عربية', quantity: '2', unit_price: '25.00' },
  { key: 2, name: 'تمر', quantity: '1', unit_price: '40.00' },
]

const SAMPLE_BUYER_VAT = '300000000000003'
// A buyer must not have the seller's own VAT number (ZATCA BR-CUSTOM-VALIDATION-01). Same rule as the backend (services/demo.py).
const ALTERNATIVE_BUYER_VAT = '311111111100003'

/** A complete, valid sample buyer (full national address) for standard (B2B) invoices. */
export const sampleBuyer = (sellerVat: string): DemoBuyer => ({
  name: 'شركة العميل التجريبية للتجارة',
  vat_number: sellerVat === SAMPLE_BUYER_VAT ? ALTERNATIVE_BUYER_VAT : SAMPLE_BUYER_VAT,
  street: 'طريق الملك فهد',
  building_number: '1234',
  additional_number: '5678',
  district: 'العليا',
  city: 'الرياض',
  province: 'منطقة الرياض',
  postal_code: '12345',
})

/** Units that can sign (onboarded) and accept the chosen invoice type. */
export const usableUnits = (units: EGSUnit[], type: InvoiceType): EGSUnit[] =>
  units.filter(
    (u) =>
      u.is_active &&
      u.onboarding_status === 'production_csid' &&
      (u.invoice_types === 'both' || u.invoice_types === (type === 'standard' ? 'standard_only' : 'simplified_only')),
  )
