import type { MatrixCell, MatrixRow, SeriesPoint } from '../api'
import type { ValueSelection } from './Details'

/** One confirmed individual measurement (series) or the matrix's documented representative for its day (raw rows). */
export type ComparisonPoint = Omit<SeriesPoint, 'rawValue' | 'rawUnit' | 'rawReference'> & { count?: number }
export interface ComparisonSeries {
  row: MatrixRow
  unit: string | null
  decimals: number | null
  points: ComparisonPoint[]
}

export function withinPeriod(date: string, from: string, to: string) {
  return (!from || date >= from) && (!to || date <= to)
}

export function matrixPoints(cells: MatrixCell[]): ComparisonPoint[] {
  return cells.filter((cell) => Boolean(cell.observationId)).map((cell) => ({
    ...cell,
    observationId: cell.observationId!,
  }))
}

export function sortedPoints(points: ComparisonPoint[], from: string, to: string) {
  return points.filter((point) => withinPeriod(point.date, from, to)).sort((a, b) => a.date.localeCompare(b.date))
}

function exact(point: ComparisonPoint): point is ComparisonPoint & { valueNum: number } {
  return point.valueNum !== null && Number.isFinite(point.valueNum) && !point.comparator
}

/** Unknown units, qualitative results and reported bounds (<, >, …) must not be used for arithmetic. */
export function comparablePoints(points: ComparisonPoint[], unit: string | null) {
  return points.filter((point) => exact(point) && point.unit !== null && point.unit === unit)
}

export function periodChange(points: ComparisonPoint[]) {
  const first = points[0]
  const last = points.at(-1)
  return points.length > 1 && first && last && exact(first) && exact(last)
    && first.unit !== null && first.unit === last.unit ? last.valueNum - first.valueNum : null
}

export function selectPoint(row: Pick<MatrixRow, 'name' | 'code' | 'decimals'>, point: ComparisonPoint): ValueSelection {
  return {
    kind: 'value', observationId: point.observationId, name: row.name, code: row.code, date: point.date,
    valueNum: point.valueNum, comparator: point.comparator, valueText: point.valueText, unit: point.unit,
    refLow: point.refLow, refHigh: point.refHigh, refText: point.refText, refComparator: point.refComparator,
    referenceStatus: point.referenceStatus, labFlag: point.labFlag, out: point.out, labName: point.labName,
    documentId: point.documentId, pageNo: point.pageNo, converted: point.converted,
    decimals: row.decimals, count: point.count,
  }
}

/** Comparison on a dimensionless scale: each curve starts at index 100 at its own first exact measurement. */
export function indexedSeries(series: ComparisonSeries[]) {
  return series.flatMap((item) => {
    const points = comparablePoints(item.points, item.unit)
    const first = points[0]
    if (points.length < 2 || !first || first.valueNum === null || first.valueNum <= 0) return []
    const baseline = first.valueNum
    return [{ ...item, baseline: first, indexed: points.map((point) => ({
      point, value: (point.valueNum! / baseline) * 100,
    })).filter(({ value }) => Number.isFinite(value)) }]
  })
}
