import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import * as services from '../../api/services'
import { useAuth } from '../../auth/useAuth'
import { sandboxVatMismatch, SANDBOX_TEST_VAT } from '../../lib/sandbox'
import { errorMessage } from '../../lib/errors'
import type { Lang } from '../../lib/format'
import { Button } from '../ui/Button'
import { Notice } from '../ui/Card'
import { useToast } from '../ui/toast-context'

/** Warns (never blocks) that the sandbox only works with ZATCA's test VAT number, and lets owners/admins switch to it in one click. */
export function SandboxVatBanner({ className = '' }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language as Lang
  const { organization, canWrite, reloadMe } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const switchToTestVat = useMutation({
    mutationFn: () => services.patchOrganization({ vat_number: SANDBOX_TEST_VAT }),
    onSuccess: async () => {
      toast.push(t('common.sandboxVat.done'), 'success')
      await reloadMe()
      void queryClient.invalidateQueries()
    },
    onError: (e) => toast.push(errorMessage(e, lang, t('common.errors.unknown')), 'error'),
  })
  if (!organization || !sandboxVatMismatch(organization)) return null
  return (
    <Notice tone="warning" className={className}>
      <div role="status" data-testid="sandbox-vat-banner" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 sm:flex-1">
          <p className="font-semibold">{t('common.sandboxVat.title')}</p>
          <p className="mt-1">{t('common.sandboxVat.body', { vat: organization.vat_number, test: SANDBOX_TEST_VAT })}</p>
          <p className="mt-1 text-xs opacity-80">{t('common.sandboxVat.next')}</p>
        </div>
        {canWrite && (
          <Button variant="secondary" className="w-full shrink-0 sm:w-auto" loading={switchToTestVat.isPending} onClick={() => switchToTestVat.mutate()}>
            {t('common.sandboxVat.action')}
          </Button>
        )}
      </div>
    </Notice>
  )
}
