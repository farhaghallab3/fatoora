import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'

const CONTROL =
  'block w-full rounded-lg border bg-white px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 focus:border-accent-500 focus:ring-1 focus:ring-accent-500 disabled:bg-slate-100 disabled:text-slate-500'

interface FieldProps {
  label: ReactNode
  error?: string
  hint?: ReactNode
  children: (id: string, invalid: boolean) => ReactNode
  className?: string
}

export function Field({ label, error, hint, children, className = '' }: FieldProps) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">
        {label}
      </label>
      {children(id, Boolean(error))}
      {hint && !error && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-red-600">
          {error}
        </p>
      )}
    </div>
  )
}

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: ReactNode
  error?: string
  hint?: ReactNode
  /** Numbers, codes and emails are typed left-to-right even on an RTL page. */
  ltr?: boolean
}

export function TextField({ label, error, hint, ltr, className = '', ...rest }: InputProps) {
  return (
    <Field label={label} error={error} hint={hint} className={className}>
      {(id, invalid) => (
        <input
          id={id}
          aria-invalid={invalid || undefined}
          dir={ltr ? 'ltr' : undefined}
          className={`${CONTROL} ${invalid ? 'border-red-400' : 'border-slate-300'} ${ltr ? 'text-start' : ''}`}
          {...rest}
        />
      )}
    </Field>
  )
}

interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label: ReactNode
  error?: string
  hint?: ReactNode
}

export function SelectField({ label, error, hint, className = '', children, ...rest }: SelectProps) {
  return (
    <Field label={label} error={error} hint={hint} className={className}>
      {(id, invalid) => (
        <select id={id} aria-invalid={invalid || undefined} className={`${CONTROL} ${invalid ? 'border-red-400' : 'border-slate-300'}`} {...rest}>
          {children}
        </select>
      )}
    </Field>
  )
}

interface TextAreaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label: ReactNode
  error?: string
}

export function TextAreaField({ label, error, className = '', ...rest }: TextAreaProps) {
  return (
    <Field label={label} error={error} className={className}>
      {(id, invalid) => <textarea id={id} aria-invalid={invalid || undefined} className={`${CONTROL} ${invalid ? 'border-red-400' : 'border-slate-300'}`} {...rest} />}
    </Field>
  )
}
