import type { KeyboardEvent, ReactNode } from 'react'
import { cx } from './cx'

export interface Column<T> {
  key: string
  header: ReactNode
  /** Cell content; defaults to `row[key]` */
  render?: (row: T) => ReactNode
  numeric?: boolean
  className?: string
}

export interface TableProps<T> {
  columns: Column<T>[]
  rows: T[]
  rowKey: (row: T) => string
  selectedKey?: string | null
  onRowClick?: (row: T) => void
  dense?: boolean
  stickyFirst?: boolean
  caption?: string
  empty?: ReactNode
}

/** `.table-wrap` > `table.table`; clickable rows are keyboard accessible (Enter/Space). */
export function Table<T>({ columns, rows, rowKey, selectedKey, onRowClick, dense, stickyFirst, caption, empty }: TableProps<T>) {
  if (rows.length === 0 && empty) return <>{empty}</>
  const onKey = (event: KeyboardEvent<HTMLTableRowElement>, row: T) => {
    if (onRowClick && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault()
      onRowClick(row)
    }
  }
  return (
    <div className="table-wrap">
      <table className={cx('table', dense && 'dense', stickyFirst && 'sticky-first')}>
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={cx(c.numeric && 'num', c.className)} scope="col">
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const key = rowKey(row)
            return (
              <tr
                key={key}
                aria-selected={selectedKey === undefined ? undefined : selectedKey === key}
                tabIndex={onRowClick ? 0 : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={onRowClick ? (e) => onKey(e, row) : undefined}
              >
                {columns.map((c) => (
                  <td key={c.key} className={cx(c.numeric && 'num', c.className)}>
                    {c.render ? c.render(row) : String((row as Record<string, unknown>)[c.key] ?? '')}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
