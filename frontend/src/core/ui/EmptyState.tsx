import type { ReactNode } from 'react'
import { cx } from './cx'
import { Icon, type IconName } from './Icon'

/** `.empty`: says what is missing and offers exactly one action. */
export function EmptyState({
  icon = 'info',
  title,
  text,
  action,
  compact,
  error,
}: {
  icon?: IconName
  title: ReactNode
  text?: ReactNode
  action?: ReactNode
  compact?: boolean
  error?: boolean
}) {
  return (
    <div className={cx('empty', compact && 'compact', error && 'error')}>
      <Icon name={icon} />
      <h2>{title}</h2>
      {text && <p>{text}</p>}
      {action}
    </div>
  )
}

export function LoadingLine({ label }: { label: ReactNode }) {
  return (
    <div className="loading-line" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  )
}
