import {
  cloneElement,
  isValidElement,
  useId,
  type InputHTMLAttributes,
  type ReactElement,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'
import { cx } from './cx'

export interface FieldProps {
  label: ReactNode
  hint?: ReactNode
  error?: ReactNode
  /** AI-extracted, unconfirmed value (dashed violet, docs/design.md "Prüfen") */
  ki?: boolean
  className?: string
  /** One form control; id / aria-invalid / aria-describedby are wired automatically */
  children: ReactElement<{ id?: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }>
}

/** `.field` > label + control + `.field-hint` / `.field-error`. */
export function Field({ label, hint, error, ki, className, children }: FieldProps) {
  const id = useId()
  const hintId = hint ? `${id}-hint` : undefined
  const errorId = error ? `${id}-error` : undefined
  const control = isValidElement(children)
    ? cloneElement(children, {
        id: children.props.id ?? id,
        'aria-invalid': error ? true : children.props['aria-invalid'],
        'aria-describedby': [errorId, hintId].filter(Boolean).join(' ') || undefined,
      })
    : children
  return (
    <div className={cx('field', ki && 'is-ki', className)}>
      <label htmlFor={children.props.id ?? id}>{label}</label>
      {control}
      {hint && (
        <small id={hintId} className="field-hint">
          {hint}
        </small>
      )}
      {error && (
        <span id={errorId} className="field-error" role="alert">
          {error}
        </span>
      )}
    </div>
  )
}

export function Input({ className, ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cx('input', className)} {...rest} />
}

export interface SelectOption {
  value: string
  label: string
}

export function Select({
  options,
  placeholder,
  className,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & { options: SelectOption[]; placeholder?: string }) {
  return (
    <select className={cx('input', className)} {...rest}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  )
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cx('input', className)} {...rest} />
}

/** Native date input; value/onChange use ISO `YYYY-MM-DD` (empty string = no date). */
export function DateInput({
  value,
  onValueChange,
  className,
  ...rest
}: Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'value'> & {
  value: string | null | undefined
  onValueChange?: (value: string | null) => void
}) {
  return (
    <input
      type="date"
      className={cx('input', className)}
      value={value ?? ''}
      onChange={(e) => onValueChange?.(e.target.value || null)}
      {...rest}
    />
  )
}

export function Checkbox({ label, className, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode }) {
  return (
    <label className={cx('inline-check', className)}>
      <input type="checkbox" {...rest} />
      <span>{label}</span>
    </label>
  )
}
