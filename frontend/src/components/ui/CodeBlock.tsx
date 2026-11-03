import { CopyButton } from './CopyButton'

/** Code is always left-to-right, even on an RTL page. */
export function CodeBlock({ code, label }: { code: string; label?: string }) {
  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
      <div className="flex items-center justify-between border-b border-white/10 px-4 py-2">
        <span className="ltr text-xs font-medium text-slate-400">{label}</span>
        <CopyButton text={code} variant="ghost" />
      </div>
      <pre dir="ltr" className="ltr overflow-x-auto p-4 text-start text-[13px] leading-relaxed text-slate-100">
        <code>{code}</code>
      </pre>
    </div>
  )
}
