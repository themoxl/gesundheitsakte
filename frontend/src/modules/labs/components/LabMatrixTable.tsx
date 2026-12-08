/**
 * Dense lab matrix: one line per parameter (name + unit suffix), optional narrow reference column, compact date
 * columns (newest first). Header row and parameter column (plus the reference column) stay put while scrolling.
 * Only values outside the printed reference are marked: warn tone + ↑/↓/! + screen-reader text.
 */
import { useEffect, useMemo, useRef, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { cx, Icon } from '@/core/ui'
import type { LabMatrix, MatrixCell, MatrixRow } from '../api'
import type { MatrixDensity } from '../matrixPrefs'
import { groupRows } from '../matrixRows'
import { formatLabNumber, formatRange, formatShortDate, formatValue, rangeLabel, referenceStatus, unitLabel } from '../units'
import { OutMark } from './bits'

interface LabMatrixTableProps {
  wrapRef: RefObject<HTMLDivElement | null>
  rows: MatrixRow[]
  /** Newest first. */
  dates: LabMatrix['dates']
  latestDate?: string
  highlightDate: string | null
  highlightReport: string | null
  onlyAbnormal: boolean
  density: MatrixDensity
  showRef: boolean
  /** Text filter active: every group with matches is shown expanded. */
  forceExpanded: boolean
  selected: { key: string; date: string } | null
  collapsed: ReadonlySet<string>
  onToggleGroup: (group: string) => void
  onChoose: (row: MatrixRow, cell: MatrixCell) => void
  onOpenRow: (row: MatrixRow) => void
}

interface RowReference {
  /** Text of the reference column (without unit when it is the row unit). */
  text: string | null
  /** Full reference with unit (tooltip, screen readers). */
  full: string | null
  varies: boolean
}

function rowReference(row: MatrixRow): RowReference {
  if (row.kind === 'derived') return { text: null, full: null, varies: false }
  const ranges = new Set(row.cells.map((cell) => formatRange(cell, row.decimals)))
  if (ranges.size > 1) return { text: null, full: null, varies: true }
  const first = row.cells[0]
  const full = first ? formatRange(first, row.decimals) : null
  const text = first && first.unit === row.unit ? rangeLabel(first, (v) => formatLabNumber(v, row.decimals)) : full
  return { text, full, varies: false }
}

export default function LabMatrixTable({
  wrapRef, rows, dates, latestDate, highlightDate, highlightReport, onlyAbnormal, density, showRef, forceExpanded,
  selected, collapsed, onToggleGroup, onChoose, onOpenRow,
}: LabMatrixTableProps) {
  const { t } = useTranslation('labs')
  const edgeRef = useRef<HTMLTableCellElement>(null)
  const targetRef = useRef<HTMLTableCellElement>(null)
  const targetDate = dates.find(({ date }) => date === highlightDate)?.date
    ?? dates.find(({ reportIds }) => highlightReport !== null && reportIds.includes(highlightReport))?.date

  useEffect(() => {
    const wrap = wrapRef.current
    if (!wrap) return
    const target = targetRef.current
    const edge = edgeRef.current
    if (target && edge) {
      wrap.scrollLeft += target.getBoundingClientRect().left - edge.getBoundingClientRect().right
    } else {
      wrap.scrollLeft = 0
    }
  }, [targetDate, dates.length, wrapRef])

  const groups = useMemo(() => groupRows(rows), [rows])
  const isHighlighted = (date: LabMatrix['dates'][number]) =>
    date.date === highlightDate || (highlightReport !== null && date.reportIds.includes(highlightReport))
  const columnClass = (day: LabMatrix['dates'][number]) =>
    cx('num', day.date === latestDate && 'lab-col-latest', isHighlighted(day) && 'lab-col-hl')
  const span = dates.length + (showRef ? 2 : 1)

  return (
    <div className="table-wrap lab-matrix-wrap" ref={wrapRef}>
      <table className="table sticky-first dense lab-matrix" data-density={density}>
        <caption className="sr-only">{t('matrix.caption')}</caption>
        <thead>
          <tr>
            <th scope="col" className="lab-col-name" ref={showRef ? undefined : edgeRef}>
              {t('matrix.parameter')}
            </th>
            {showRef && (
              <th scope="col" className="lab-col-ref" ref={edgeRef}>
                <abbr title={t('matrix.reference')}>{t('matrix.refShort')}</abbr>
              </th>
            )}
            {dates.map((day) => {
              const latest = day.date === latestDate
              const labs = day.labNames.join(', ')
              const title = [formatDate(day.date), latest ? t('matrix.latest') : null, labs || null].filter(Boolean).join(' · ')
              return (
                <th
                  key={day.date}
                  scope="col"
                  className={columnClass(day)}
                  title={title}
                  ref={day.date === targetDate ? targetRef : undefined}
                >
                  <time dateTime={day.date}>{formatShortDate(day.date)}</time>
                  {density === 'comfort' && labs && <small className="lab-col-lab">{labs}</small>}
                  {latest && <span className="sr-only"> {t('matrix.latest')}</span>}
                </th>
              )
            })}
          </tr>
        </thead>
        {groups.map(([group, groupRows]) => {
          const expanded = forceExpanded || !collapsed.has(group)
          const outCount = latestDate
            ? groupRows.filter((row) => row.cells.some((cell) => cell.date === latestDate && cell.out)).length
            : 0
          return (
            <tbody key={group} data-panel={group}>
              <tr className="lab-group">
                <th scope="rowgroup" colSpan={span}>
                  <button type="button" className="lab-group-toggle" aria-expanded={expanded} disabled={forceExpanded}
                    onClick={() => onToggleGroup(group)}>
                    <Icon name={expanded ? 'chevron-down' : 'chevron-right'} />
                    <span className="lab-group-name">{t(`panels.${group}`, { defaultValue: group })}</span>
                    <span className="lab-group-count" aria-hidden="true">{groupRows.length}</span>
                    <span className="sr-only">{t('matrix.groupParameters', { count: groupRows.length })}</span>
                    {outCount > 0 && latestDate && (
                      <>
                        <span className="lab-group-out" aria-hidden="true"
                          title={t('matrix.groupOutTitle', { count: outCount, date: formatDate(latestDate) })}>
                          {t('matrix.groupOut', { count: outCount })}
                        </span>
                        <span className="sr-only">{t('matrix.groupOutTitle', { count: outCount, date: formatDate(latestDate) })}</span>
                      </>
                    )}
                  </button>
                </th>
              </tr>
              {expanded && groupRows.map((row) => (
                <MatrixLine key={row.key} row={row} dates={dates} columnClass={columnClass} onlyAbnormal={onlyAbnormal}
                  showRef={showRef} selected={selected} onChoose={onChoose} onOpenRow={onOpenRow} />
              ))}
            </tbody>
          )
        })}
      </table>
    </div>
  )
}

function MatrixLine({ row, dates, columnClass, onlyAbnormal, showRef, selected, onChoose, onOpenRow }: {
  row: MatrixRow
  dates: LabMatrix['dates']
  columnClass: (day: LabMatrix['dates'][number]) => string
  onlyAbnormal: boolean
  showRef: boolean
  selected: { key: string; date: string } | null
  onChoose: (row: MatrixRow, cell: MatrixCell) => void
  onOpenRow: (row: MatrixRow) => void
}) {
  const { t } = useTranslation('labs')
  const cells = new Map(row.cells.map((cell) => [cell.date, cell]))
  const reference = rowReference(row)
  const unit = unitLabel(row.unit)
  const referenceTitle = reference.varies ? t('matrix.varies') : reference.full
  const label = [
    unit ? `${row.name} (${unit})` : row.name,
    referenceTitle ? `${t('matrix.reference')}: ${referenceTitle}` : null,
  ].filter(Boolean).join(' · ')
  return (
    <tr aria-selected={selected?.key === row.key}
      className={cx(row.kind === 'derived' && 'lab-derived-row', row.kind === 'unmapped' && 'lab-unmapped-row')}>
      <th scope="row">
        <div className="lab-name">
          {row.kind === 'unmapped' ? (
            <span className="lab-name-text" title={label}>{row.name}</span>
          ) : (
            <button type="button" className="lab-row-link lab-name-text" onClick={() => onOpenRow(row)}
              title={`${label} – ${t('matrix.openTrend')}`}>
              {row.name}
            </button>
          )}
          {unit && <span className="lab-unit">{unit}</span>}
          {!showRef && referenceTitle && <span className="sr-only">, {t('matrix.reference')} {referenceTitle}</span>}
        </div>
      </th>
      {showRef && (
        <td className="lab-ref">
          <div className={cx('lab-ref-text', reference.varies && 'lab-ref-varies')} title={referenceTitle ?? undefined}>
            {reference.varies ? t('matrix.varies') : reference.text}
          </div>
        </td>
      )}
      {dates.map((day) => {
        const cell = cells.get(day.date)
        const column = columnClass(day)
        if (!cell || (onlyAbnormal && !cell.out)) {
          return <td key={day.date} className={column} aria-label={t('matrix.missing')} />
        }
        const active = selected?.key === row.key && selected.date === day.date
        const otherUnit = cell.valueNum !== null && cell.unit !== row.unit
        const cellRange = row.kind === 'derived' ? null : formatRange(cell, row.decimals)
        const rangeText = cellRange && t('matrix.referenceValue', { range: cellRange })
        const position = row.kind === 'derived' ? null : t(`position.${referenceStatus(cell)}`)
        const value = formatValue(cell, row.decimals)
        return (
          <td
            key={day.date}
            className={cx(column, 'lab-cell', cell.out && 'lab-out', active && 'lab-cell-active')}
            title={[value, position, rangeText, cell.labName].filter(Boolean).join(' · ')}
            tabIndex={0}
            aria-selected={active}
            onClick={() => onChoose(row, cell)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault()
                onChoose(row, cell)
              }
            }}
          >
            <span className="lab-val">{value}</span>
            {otherUnit && <small className="lab-cell-unit"> {unitLabel(cell.unit) || cell.unit || t('units.unspecified')}</small>}
            <OutMark flag={cell.out} />
            {position && <span className="sr-only"> {position}{reference.varies && rangeText && <span> {rangeText}</span>}</span>}
          </td>
        )
      })}
    </tr>
  )
}
