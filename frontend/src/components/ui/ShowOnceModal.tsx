import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TriangleAlert } from 'lucide-react'
import { Button } from './Button'
import { Modal } from './Modal'
import { CopyButton } from './CopyButton'

interface Props {
  title: string
  /** What the secret is, e.g. "API key" / "Webhook secret". */
  secretLabel: string
  secret: string
  /** Called when the user confirms they stored it. The parent must then drop the secret from its state. */
  onClose: () => void
}

/**
 * Shows a secret that the server will never show again (API key, webhook signing secret).
 * It cannot be dismissed by Escape or a click outside, and closing needs the explicit
 * "I have saved it" confirmation, so a stray click cannot lose it.
 */
export function ShowOnceModal({ title, secretLabel, secret, onClose }: Props) {
  const { t } = useTranslation()
  const [saved, setSaved] = useState(false)

  return (
    <Modal
      title={title}
      dismissible={false}
      onClose={onClose}
      footer={
        <Button onClick={onClose} disabled={!saved}>
          {t('once.done')}
        </Button>
      }
    >
      <div role="alert" className="mb-4 flex gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
        <TriangleAlert className="mt-0.5 size-5 shrink-0" />
        <p>{t('once.warning', { what: secretLabel })}</p>
      </div>
      <p className="mb-1 text-sm font-medium text-slate-700">{secretLabel}</p>
      <div className="flex flex-wrap items-center gap-2">
        <code data-testid="secret-value" dir="ltr" className="ltr min-w-0 flex-1 break-all rounded-lg bg-slate-900 px-3 py-2.5 text-start text-sm text-emerald-300">
          {secret}
        </code>
        <CopyButton text={secret} variant="primary" size="md" />
      </div>
      <label className="mt-4 flex cursor-pointer items-start gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={saved} onChange={(event) => setSaved(event.target.checked)} className="mt-0.5 size-4 rounded border-slate-300" />
        <span>{t('once.ack', { what: secretLabel })}</span>
      </label>
    </Modal>
  )
}
