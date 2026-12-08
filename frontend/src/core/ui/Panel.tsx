import { Fragment, type ReactNode } from 'react'
import { cx } from './cx'

export interface PanelProps {
  title?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
  children?: ReactNode
  className?: string
  bodyClassName?: string
}

/** `.panel` > `.panel-head` / `.panel-body` / `.panel-foot`. */
export function Panel({ title, actions, footer, children, className, bodyClassName }: PanelProps) {
  return (
    <section className={cx('panel', className)}>
      {(title || actions) && (
        <div className="panel-head">
          {title && <h3>{title}</h3>}
          {actions}
        </div>
      )}
      <div className={cx('panel-body', bodyClassName)}>{children}</div>
      {footer && <div className="panel-foot">{footer}</div>}
    </section>
  )
}

export function Card({ title, children, className }: { title?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cx('card', className)}>
      {title && <h3>{title}</h3>}
      {children}
    </div>
  )
}

/** Definition list `.kv` for details. */
export function KeyValue({ items }: { items: Array<[ReactNode, ReactNode]> }) {
  return (
    <dl className="kv">
      {items.map(([key, value], index) => (
        <Fragment key={index}>
          <dt>{key}</dt>
          <dd>{value ?? '–'}</dd>
        </Fragment>
      ))}
    </dl>
  )
}
