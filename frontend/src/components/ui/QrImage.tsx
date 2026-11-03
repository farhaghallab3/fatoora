import { useEffect, useState } from 'react'
import QRCode from 'qrcode'

/** Renders a QR code image. The invoice QR payload is the base64 TLV string; the QR encodes that text. */
export function QrImage({ text, label, size = 200 }: { text: string; label: string; size?: number }) {
  const [url, setUrl] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    QRCode.toDataURL(text, { errorCorrectionLevel: 'M', margin: 1, width: size * 2 })
      .then((dataUrl) => !cancelled && setUrl(dataUrl))
      .catch(() => !cancelled && setUrl(null))
    return () => {
      cancelled = true
    }
  }, [text, size])

  if (!url) return <div className="animate-pulse rounded-lg bg-slate-200" style={{ width: size, height: size }} />
  return <img src={url} alt={label} width={size} height={size} className="rounded-lg border border-slate-200 bg-white p-1" />
}
