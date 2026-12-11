/** Pure descriptive statistics across confirmed observations. No thresholds, extrapolation or weighting by time. */
import type { Bucket, Series, SeriesPoint } from './api'

export const DAY_MS = 86_400_000

/** Local calendar date number, independent of DST/23h days. */
export function dayIndex(value: string | Date): number {
  const date = typeof value === 'string' ? new Date(value.length === 10 ? `${value}T12:00:00` : value) : value
  return Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / DAY_MS)
}

function monthIndex(value: string): number {
  const date = new Date(value)
  return date.getFullYear() * 12 + date.getMonth()
}

/** Gaps are deliberately not connected in line charts; there is no value on an unrecorded day/bucket. */
export function hasGap(previous: string, current: string, bucket: Bucket): boolean {
  if (bucket === 'month') return monthIndex(current) - monthIndex(previous) > 1
  return dayIndex(current) - dayIndex(previous) > (bucket === 'week' ? 7 : 1)
}

/** A null sentinel breaks the rendered line. It is never counted or selectable as a measurement. */
export function withGaps(points: SeriesPoint[], bucket: Bucket): Array<Omit<SeriesPoint, 'v'> & { v: number | null }> {
  return points.flatMap((point, index) => {
    const previous = points[index - 1]
    if (!previous || !hasGap(previous.t, point.t, bucket)) return [point]
    const middle = new Date((Date.parse(previous.t) + Date.parse(point.t)) / 2).toISOString()
    return [{ t: middle, v: null, min: null, max: null, n: 0, id: null }, point]
  })
}

export interface DescriptiveStats {
  count: number
  mean: number
  min: number
  max: number
}

/** Bucket means are weighted by their underlying measurement counts, never mean-of-means. */
export function describe(points: SeriesPoint[]): DescriptiveStats | null {
  let count = 0
  let sum = 0
  let min = Infinity
  let max = -Infinity
  for (const point of points) {
    if (!Number.isFinite(point.v) || !Number.isFinite(point.n) || point.n <= 0) continue
    count += point.n
    sum += point.v * point.n
    min = Math.min(min, point.min ?? point.v)
    max = Math.max(max, point.max ?? point.v)
  }
  return count ? { count, mean: sum / count, min, max } : null
}

export function primaryPoints(series: Series | undefined): SeriesPoint[] {
  return series?.components.find((item) => item.key === (series.type === 'bp' ? 'systolic' : 'value'))?.points ?? []
}

/** One confirmed primary component = one measurement, not SYS + DIA + optional pulse. */
export function measuredDays(points: SeriesPoint[]): Map<number, number> {
  const byDay = new Map<number, number>()
  for (const point of points) {
    const day = dayIndex(point.t)
    if (!Number.isFinite(day) || point.n <= 0 || !Number.isFinite(point.v)) continue
    byDay.set(day, (byDay.get(day) ?? 0) + point.n)
  }
  return byDay
}

/** Display a bounded strip of days, while preserving the original dates and count of each day. */
export function coverageStrip(points: SeriesPoint[], from: string | null, to: string): Array<{ date: string; count: number }> {
  const byDay = measuredDays(points)
  const end = dayIndex(to)
  const first = from ? dayIndex(from) : byDay.size ? Math.min(...byDay.keys()) : end
  const start = Math.max(first, end - 89)
  const output: Array<{ date: string; count: number }> = []
  for (let day = start; day <= end; day++) {
    output.push({ date: new Date(day * DAY_MS).toISOString().slice(0, 10), count: byDay.get(day) ?? 0 })
  }
  return output
}
