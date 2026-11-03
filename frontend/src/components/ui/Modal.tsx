import { useEffect, useRef, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './Button'

interface ModalProps {
  title: ReactNode
  children: ReactNode
  onClose: () => void
  footer?: ReactNode
  /** Backdrop click and Escape do nothing (used when closing would lose something, like a secret shown once). */
  dismissible?: boolean
  size?: 'md' | 'lg'
}

export function Modal({ title, children, onClose, footer, dismissible = true, size = 'md' }: ModalProps) {
  const ref = useRef<HTMLDivElement>(null)
  // Callers pass a fresh onClose on every render; keep the latest one in a ref so the effects below do not re-run
  // (re-running the focus effect after each keystroke used to steal focus from the inputs inside the dialog).
  const onCloseRef = useRef(onClose)
  useEffect(() => {
    onCloseRef.current = onClose
  })

  useEffect(() => {
    // Focus the dialog itself unless something inside (an autoFocus input) already has the focus.
    if (ref.current && !ref.current.contains(document.activeElement)) ref.current.focus()
  }, [])

  useEffect(() => {
    if (!dismissible) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onCloseRef.current()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [dismissible])

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/50 p-0 sm:items-center sm:p-4" onMouseDown={dismissible ? onClose : undefined}>
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : undefined}
        onMouseDown={(event) => event.stopPropagation()}
        className={`max-h-[92vh] w-full overflow-y-auto rounded-t-2xl bg-white shadow-xl outline-none sm:rounded-2xl ${size === 'lg' ? 'sm:max-w-2xl' : 'sm:max-w-lg'}`}
      >
        <div className="border-b border-slate-100 px-5 py-4">
          <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
        </div>
        <div className="px-5 py-4">{children}</div>
        {footer && <div className="sticky bottom-0 flex flex-wrap justify-end gap-2 border-t border-slate-100 bg-slate-50 px-5 py-3">{footer}</div>}
      </div>
    </div>
  )
}

interface ConfirmProps {
  title: ReactNode
  body: ReactNode
  confirmLabel: string
  onConfirm: () => void
  onCancel: () => void
  loading?: boolean
  danger?: boolean
}

export function ConfirmDialog({ title, body, confirmLabel, onConfirm, onCancel, loading, danger = true }: ConfirmProps) {
  const { t } = useTranslation()
  return (
    <Modal
      title={title}
      onClose={onCancel}
      footer={
        <>
          <Button variant="secondary" onClick={onCancel} disabled={loading}>
            {t('common.actions.cancel')}
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm} loading={loading}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <p className="text-sm text-slate-600">{body}</p>
    </Modal>
  )
}
