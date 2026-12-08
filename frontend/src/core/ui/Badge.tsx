import type { ButtonHTMLAttributes, CSSProperties, ReactNode } from 'react'
import { cx } from './cx'

export type Tone = 'ok' | 'warn' | 'danger' | 'info' | 'ki' | 'neutral' | 'accent'

/** `.badge` = state (ok/warn/danger: medical meaning; info: technical; ki: unconfirmed AI). */
export function Badge({ tone, children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span className={cx('badge', tone, className)} title={title}>
      {children}
    </span>
  )
}

/** CSS value for a person colour: `person-3` -> `var(--person-3)`, `#rrggbb` -> as is. */
export function personColorVar(color: string | null | undefined): string {
  if (!color) return 'var(--person-1)'
  return color.startsWith('#') ? color : `var(--${color})`
}

export function PersonBadge({ name, color }: { name: string; color?: string | null }) {
  return (
    <span className="badge person" style={{ '--person': personColorVar(color) } as CSSProperties}>
      {name}
    </span>
  )
}

/** `.status-chip` = filter with counter (aria-pressed). */
export function StatusChip({
  tone,
  count,
  pressed,
  children,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone | 'all'; count?: number; pressed?: boolean }) {
  return (
    <button type="button" className={cx('status-chip', tone, className)} aria-pressed={pressed} {...rest}>
      <span className="dot" aria-hidden="true" />
      {children}
      {count !== undefined && <strong>{count}</strong>}
    </button>
  )
}
