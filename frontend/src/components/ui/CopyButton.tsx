import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, Copy } from 'lucide-react'
import { copyText } from '../../lib/clipboard'
import { Button } from './Button'

interface Props {
  text: string
  label?: string
  onCopied?: () => void
  size?: 'sm' | 'md'
  variant?: 'primary' | 'secondary' | 'ghost'
}

export function CopyButton({ text, label, onCopied, size = 'sm', variant = 'secondary' }: Props) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)

  const copy = async () => {
    if (await copyText(text)) {
      setCopied(true)
      onCopied?.()
      window.setTimeout(() => setCopied(false), 2000)
    }
  }

  return (
    <Button variant={variant} size={size} onClick={copy} icon={copied ? <Check className="size-4 text-emerald-600" /> : <Copy className="size-4" />}>
      {copied ? t('common.actions.copied') : (label ?? t('common.actions.copy'))}
    </Button>
  )
}
