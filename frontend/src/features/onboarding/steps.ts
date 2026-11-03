import type { InvoiceTypes, OnboardingStatus } from '../../api/types'

/** The wizard steps, in order. `id` is also the i18n key under onboarding.steps.<id>. */
export const STEPS = ['create', 'csr', 'otp', 'checks', 'production', 'done'] as const
export type StepId = (typeof STEPS)[number]

export const stepIndex = (id: StepId): number => STEPS.indexOf(id)

/**
 * Which step to show for an EGS unit, from its onboarding_status (the backend is the source of truth, so a page reload,
 * another browser or a failed step always resumes in the right place).
 *
 *   no unit yet           -> create the unit
 *   not_started           -> generate the CSR
 *   csr_generated         -> enter the OTP and request the Compliance CSID
 *   failed                -> back to the OTP when a CSR exists (the OTP was refused or expired), else to the CSR step
 *   compliance_csid       -> run the compliance checks
 *   compliance_checked    -> request the Production CSID
 *   production_csid       -> done
 */
export function stepForStatus(status: OnboardingStatus | null | undefined, hasCsr = false): StepId {
  switch (status) {
    case undefined:
    case null:
      return 'create'
    case 'not_started':
      return 'csr'
    case 'csr_generated':
      return 'otp'
    case 'failed':
      return hasCsr ? 'otp' : 'csr'
    case 'compliance_csid':
      return 'checks'
    case 'compliance_checked':
      return 'production'
    case 'production_csid':
      return 'done'
    default:
      return 'create'
  }
}

export type StepState = 'done' | 'current' | 'upcoming'

export function stepStates(current: StepId): { id: StepId; state: StepState }[] {
  const at = stepIndex(current)
  return STEPS.map((id, index) => ({
    id,
    // the last step is a celebration, not a task: it is "done" as soon as it is reached
    state: index < at || (index === at && id === 'done') ? 'done' : index === at ? 'current' : 'upcoming',
  }))
}

/** The sample documents ZATCA wants checked for a unit: invoice, credit note and debit note per invoice type. */
export function expectedChecks(invoiceTypes: InvoiceTypes): string[] {
  const kinds = invoiceTypes === 'both' ? ['standard', 'simplified'] : [invoiceTypes === 'standard_only' ? 'standard' : 'simplified']
  return kinds.flatMap((kind) => ['invoice', 'credit_note', 'debit_note'].map((doc) => `${kind}_${doc}`))
}
