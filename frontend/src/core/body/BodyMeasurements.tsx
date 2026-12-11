/**
 * Measurements at a body part, in the entries panel of the body page: lab values by panel and vital signs by
 * organ system, each with its latest value, the reference recorded with it (labs), a small history line and the
 * date. The server decides what belongs to a body part and whether a value lies outside the reference of its
 * lab; nothing here assesses a value. Units, numbers and reference ranges are formatted by the labs module's
 * own helpers, so a value reads the same here and in the lab matrix.
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatDateTime } from '@/core/format'
import { LoadingLine } from '@/core/ui'
import { formatLabNumber, formatRange, formatValue, unitLabel, type RangeLike } from '@/core/observations/format'
import type { BodyMeasurement, BodyMeasurementGroup } from './api'

/** Translation of the name of the module a group comes from. */
const MODULE_NAMES: Record<string, string> = { labs: 'labs:nav.title', vitals: 'vitals:nav.mainTitle' }
/** How the labs module words the position of a value relative to the reference printed by the lab. */
const OUT_TEXT: Record<string, string> = { H: 'labs:flag.above', L: 'labs:flag.below', '!': 'labs:flag.qualitative' }
const OUT_SYMBOL: Record<string, string> = { H: '↑', L: '↓' }

export const measurementCount = (groups: readonly BodyMeasurementGroup[] | undefined): number =>
  (groups ?? []).reduce((sum, group) => sum + group.items.length, 0)

const SPARK = { width: 56, height: 18, pad: 2.5 }

/**
 * The history of one value as a line: straight segments between the values, in time, scaled to the smallest and
 * the largest value of the series itself. The numbers are in the table; the line only shows the course.
 */
export function sparkPoints(series: BodyMeasurement['series']): Array<[x: number, y: number]> {
  const times = series.map((point) => Date.parse(point.at))
  const values = series.map((point) => point.value)
  const [from, to] = [Math.min(...times), Math.max(...times)]
  const [low, high] = [Math.min(...values), Math.max(...values)]
  const { width, height, pad } = SPARK
  const round = (value: number) => Math.round(value * 10) / 10
  return series.map((point, i) => [
    round(to === from ? width / 2 : pad + ((times[i] - from) / (to - from)) * (width - 2 * pad)),
    round(high === low ? height / 2 : height - pad - ((point.value - low) / (high - low)) * (height - 2 * pad)),
  ])
}

function Sparkline({ item, unit, vitals }: { item: BodyMeasurement; unit: string; vitals: boolean }) {
  const { t } = useTranslation('body')
  if (item.series.length < 2) return null
  const points = sparkPoints(item.series)
  const values = item.series.map((point) => point.value)
  const last = points[points.length - 1]
  const label = t(vitals ? 'measurements.historyVitals' : 'measurements.historyLabs', {
    name: item.name,
    count: item.series.length,
    from: formatDate(item.series[0].at),
    to: formatDate(item.series[item.series.length - 1].at),
    low: formatLabNumber(Math.min(...values), item.decimals),
    high: formatLabNumber(Math.max(...values), item.decimals),
    unit: unit ? ` ${unit}` : '',
  })
  return (
    <svg className="body-spark" viewBox={`0 0 ${SPARK.width} ${SPARK.height}`} role="img" aria-label={label}>
      <title>{label}</title>
      <path className="body-spark-line" d={points.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join('')} />
      <path className="body-spark-last" d={`M${last[0]} ${last[1]}h0`} />
    </svg>
  )
}

function Group({ group, note }: { group: BodyMeasurementGroup; note: boolean }) {
  const { t } = useTranslation('body')
  const vitals = group.module === 'vitals'
  const kind = t(vitals ? 'measurements.vitals' : 'measurements.labs')
  const name = group.label ?? t(`labs:panels.${group.key}`, { defaultValue: group.key })
  const title = `${kind} · ${name}`
  const moduleName = t(MODULE_NAMES[group.module] ?? '', { defaultValue: group.module })
  const withReference = !vitals

  return (
    <section className="body-group body-meas" aria-label={title} data-reference={withReference || undefined}>
      <h3 className="body-group-head">
        <span>{title}</span>
        <span className="body-count">
          <span aria-hidden="true">{group.items.length}</span>
          <span className="sr-only">{t('measurements.count', { count: group.items.length })}</span>
        </span>
        {group.url && (
          <Link className="body-meas-source" to={group.url}>
            {t('measurements.from', { module: moduleName })}
          </Link>
        )}
      </h3>
      {/* Rows are laid out as grids (two lines in a narrow panel), so the table roles are spelled out. */}
      <table className="body-meas-table" role="table">
        <thead role="rowgroup">
          <tr role="row">
            <th role="columnheader" scope="col">{t('measurements.columns.name')}</th>
            <th role="columnheader" scope="col" className="body-meas-value">{t('measurements.columns.value')}</th>
            {withReference && <th role="columnheader" scope="col" className="body-meas-ref">{t('measurements.columns.reference')}</th>}
            <th role="columnheader" scope="col" className="body-meas-spark">{t('measurements.columns.history')}</th>
            <th role="columnheader" scope="col" className="body-meas-date">{t('measurements.columns.date')}</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {group.items.map((item) => {
            const unit = item.value === null ? '' : vitals ? (item.unit ?? '') : unitLabel(item.unit)
            const value = formatValue({ valueNum: item.value, comparator: item.comparator, valueText: item.valueText }, item.decimals)
            // The unit stands beside the value; the range is in the same unit.
            const reference: RangeLike = { refLow: item.refLow, refHigh: item.refHigh, refText: item.refText, refComparator: item.refComparator as RangeLike['refComparator'] }
            const range = withReference ? formatRange(reference, item.decimals) : null
            const position = item.out ? t(OUT_TEXT[item.out] ?? 'labs:flag.printed') : null
            return (
              <tr key={item.code} role="row" data-out={item.out ? '' : undefined}>
                <th role="rowheader" scope="row" className="body-meas-name">
                  {item.url ? <Link to={item.url}>{item.name}</Link> : item.name}
                </th>
                <td role="cell" className="body-meas-value" title={position ?? undefined}>
                  <span className="body-meas-number">{value}</span>
                  {unit && <span className="body-meas-unit"> {unit}</span>}
                  {/* The same marker as in the lab matrix: an arrow or "!" in the warn tone, never colour alone. */}
                  <span className="body-meas-mark" aria-hidden="true">{item.out ? (OUT_SYMBOL[item.out] ?? '!') : ''}</span>
                  {position && <span className="sr-only"> {position}</span>}
                </td>
                {withReference && (
                  <td role="cell" className="body-meas-ref" data-label={t('measurements.referenceShort')}>
                    {range ?? '–'}
                  </td>
                )}
                <td role="cell" className="body-meas-spark">
                  <Sparkline item={item} unit={unit} vitals={vitals} />
                </td>
                <td role="cell" className="body-meas-date">
                  <time dateTime={item.at}>{item.precision === 'date' ? formatDate(item.at) : formatDateTime(item.at)}</time>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {note && <p className="body-meas-note">{t(vitals ? 'measurements.noteVitals' : 'measurements.noteLabs')}</p>}
    </section>
  )
}

export interface BodyMeasurementsProps {
  /** The request for the measurements of the selection. It loads apart from the entries and never holds them up. */
  query: { data?: BodyMeasurementGroup[]; isLoading: boolean; error: unknown }
}

/** One section per lab panel or vital-sign system. A body part without measurements shows nothing at all. */
export function BodyMeasurements({ query }: BodyMeasurementsProps) {
  const { t } = useTranslation('body')
  if (query.isLoading) return <LoadingLine label={t('measurements.loading')} />
  if (query.error) {
    return (
      <p className="body-panel-error" role="alert">
        {t('measurements.error')} {errorMessage(query.error, t, 'body')}
      </p>
    )
  }
  const groups = query.data ?? []
  // What value and line are is said once per kind, below its last section.
  const last = (index: number) => !groups.slice(index + 1).some((group) => group.module === groups[index].module)
  return <>{groups.map((group, index) => <Group key={group.id} group={group} note={last(index)} />)}</>
}
