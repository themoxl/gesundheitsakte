import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { cx } from './cx'
import { Icon, type IconName } from './Icon'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'default' | 'primary' | 'ghost' | 'danger' | 'danger-primary'
  size?: 'small' | 'normal' | 'large'
  icon?: IconName
  busy?: boolean
}

/** `.btn` with variants (docs/design.md §7). One primary button per area. */
export function Button({ variant = 'default', size = 'normal', icon, busy, className, children, type, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type={type ?? 'button'}
      className={cx(
        'btn',
        variant === 'primary' && 'primary',
        variant === 'ghost' && 'ghost',
        variant === 'danger' && 'danger',
        variant === 'danger-primary' && 'danger primary',
        size === 'small' && 'small',
        size === 'large' && 'large',
        className,
      )}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {busy ? <span className="spinner" aria-hidden="true" /> : icon ? <Icon name={icon} /> : null}
      {children}
    </button>
  )
}

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName
  /** Required: used as aria-label and title */
  label: string
  pressed?: boolean
}

/** `.icon-btn` - always labelled (aria-label + title). */
export function IconButton({ icon, label, pressed, className, type, ...rest }: IconButtonProps) {
  return (
    <button
      type={type ?? 'button'}
      className={cx('icon-btn', className)}
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      {...rest}
    >
      <Icon name={icon} />
    </button>
  )
}

export function TextButton({ className, type, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { children: ReactNode }) {
  return (
    <button type={type ?? 'button'} className={cx('text-btn', className)} {...rest}>
      {children}
    </button>
  )
}
