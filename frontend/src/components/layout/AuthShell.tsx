import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckCircle2 } from 'lucide-react'
import { LanguageToggle } from './LanguageToggle'

export function AuthShell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  const { t } = useTranslation()
  const points = t('auth.brandPoints', { returnObjects: true }) as string[]
  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-accent-900 p-10 text-white lg:flex">
        <div className="pointer-events-none absolute -end-24 -top-24 size-96 rounded-full bg-accent-700/50 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 -start-16 size-96 rounded-full bg-accent-500/30 blur-3xl" />
        <div className="relative flex items-center gap-2 text-xl font-bold">
          <span className="flex size-9 items-center justify-center rounded-xl bg-white/15">F</span>
          {t('common.appName')}
        </div>
        <div className="relative max-w-md">
          <h1 className="text-3xl font-bold leading-snug">{t('auth.brandTitle')}</h1>
          <p className="mt-4 text-accent-200">{t('auth.brandBody')}</p>
          <ul className="mt-8 space-y-3">
            {Array.isArray(points) &&
              points.map((point) => (
                <li key={point} className="flex items-center gap-3 text-accent-100">
                  <CheckCircle2 className="size-5 text-emerald-300" />
                  {point}
                </li>
              ))}
          </ul>
        </div>
        <p className="relative text-sm text-accent-300">{t('common.tagline')}</p>
      </aside>
      <main className="flex flex-col px-4 py-6 sm:px-10">
        <div className="flex justify-end">
          <LanguageToggle />
        </div>
        <div className={`m-auto w-full py-8 ${wide ? 'max-w-3xl' : 'max-w-md'}`}>{children}</div>
      </main>
    </div>
  )
}
