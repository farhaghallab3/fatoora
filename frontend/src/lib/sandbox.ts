import type { Environment } from '../api/types'

/** ZATCA's developer-portal sandbox issues one shared test certificate, bound to this VAT number only. */
export const SANDBOX_TEST_VAT = '399999999900003'

/** True when the organization is in the sandbox with a VAT number the sandbox certificate will not accept. */
export const sandboxVatMismatch = (org: { environment: Environment; vat_number: string } | null | undefined): boolean =>
  org?.environment === 'sandbox' && org.vat_number !== SANDBOX_TEST_VAT
