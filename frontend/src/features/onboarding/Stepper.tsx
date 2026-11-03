import { useTranslation } from 'react-i18next'
import { Check } from 'lucide-react'
import { stepStates, type StepId } from './steps'

export function Stepper({ current }: { current: StepId }) {
  const { t } = useTranslation()
  const states = stepStates(current)
  return (
    <ol aria-label={t('onboarding.title')} className="grid gap-3 sm:grid-cols-6">
      {states.map(({ id, state }, index) => (
        <li
          key={id}
          data-step={id}
          data-state={state}
          aria-current={state === 'current' ? 'step' : undefined}
          className={`flex items-center gap-3 rounded-xl border px-3 py-2.5 sm:flex-col sm:items-start sm:gap-2 ${
            state === 'current'
              ? 'border-accent-300 bg-accent-50'
              : state === 'done'
                ? 'border-emerald-200 bg-emerald-50/60'
                : 'border-slate-200 bg-white'
          }`}
        >
          <span
            className={`flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
              state === 'done' ? 'bg-emerald-600 text-white' : state === 'current' ? 'bg-accent-700 text-white' : 'bg-slate-200 text-slate-600'
            }`}
          >
            {state === 'done' ? <Check className="size-4" /> : <span className="num">{index + 1}</span>}
          </span>
          <span className={`text-sm font-medium ${state === 'upcoming' ? 'text-slate-500' : 'text-slate-900'}`}>{t(`onboarding.steps.${id}`)}</span>
        </li>
      ))}
    </ol>
  )
}
