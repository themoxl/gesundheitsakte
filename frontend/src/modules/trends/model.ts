import { api, unwrap, type Schemas } from '@/core/api'

export type EcgTrend = Schemas['EcgTrendRead']
export type VitalSeries = Schemas['VitalsSeriesRead']
export const TYPES = ['bp', 'pulse', 'resting_pulse', 'spo2', 'respiratory_rate', 'temperature', 'weight', 'height', 'bmi'] as const
export type VitalType = (typeof TYPES)[number]

export const METRIC_GROUPS = ['circulation', 'respiration', 'body'] as const
export type MetricGroup = (typeof METRIC_GROUPS)[number]

export interface DayPoint {
  day: string
  mean: number
  low: number
  high: number
  count: number
}

export const METRICS = [
  { key: 'systolic', type: 'bp', component: 'systolic', unit: 'mmHg', color: 0, group: 'circulation' },
  { key: 'diastolic', type: 'bp', component: 'diastolic', unit: 'mmHg', color: 1, group: 'circulation' },
  { key: 'pulse', type: 'pulse', component: 'value', unit: '/min', color: 2, group: 'circulation' },
  { key: 'restingPulse', type: 'resting_pulse', component: 'value', unit: '/min', color: 3, group: 'circulation' },
  { key: 'spo2', type: 'spo2', component: 'value', unit: '%', color: 1, group: 'respiration' },
  { key: 'respiratoryRate', type: 'respiratory_rate', component: 'value', unit: '/min', color: 2, group: 'respiration' },
  { key: 'temperature', type: 'temperature', component: 'value', unit: '°C', color: 4, group: 'body' },
  { key: 'weight', type: 'weight', component: 'value', unit: 'kg', color: 0, group: 'body' },
  { key: 'height', type: 'height', component: 'value', unit: 'cm', color: 1, group: 'body' },
  { key: 'bmi', type: 'bmi', component: 'value', unit: 'kg/m²', color: 3, group: 'body' },
] as const
export type Metric = (typeof METRICS)[number]
export type MetricKey = Metric['key']
export type DailyMetrics = Record<MetricKey, DayPoint[]>
export interface DatePeriod { from: string; to: string }

export function isDay(value: string | null): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(`${value}T12:00:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function shiftDay(day: string, delta: number): string {
  const date = new Date(`${day}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + delta)
  return date.toISOString().slice(0, 10)
}

export function dayOf(timestamp: string): string {
  const date = new Date(timestamp)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function dayTime(day: string): number {
  // Both day-aggregates and date-only ECGs occupy the same calendar day; no invented clock time.
  return Date.parse(`${day}T12:00:00Z`)
}

export function daysIn(period: DatePeriod): string[] {
  const n = Math.round((dayTime(period.to) - dayTime(period.from)) / 86_400_000) + 1
  return Array.from({ length: Math.max(0, Math.min(n, 366)) }, (_, i) => shiftDay(period.from, i))
}

export const inPeriod = (day: string, period: DatePeriod) => day >= period.from && day <= period.to

export function localTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Berlin'
}

export function loadVitalSeries(personId: string, type: VitalType, period: DatePeriod) {
  return unwrap(api.GET('/api/v1/vitals/series', {
    params: { query: { person_id: personId, type, bucket: 'day', date_from: period.from, date_to: period.to, tz: localTimezone() } },
  }))
}

export function loadEcgTrends(personId: string, period: DatePeriod) {
  return unwrap(api.GET('/api/v1/ecg/trends', { params: { query: { person_id: personId, date_from: period.from, date_to: period.to, limit: 5000 } } }))
}

export function collectDaily(series: Partial<Record<VitalType, VitalSeries>>, period: DatePeriod): DailyMetrics {
  return Object.fromEntries(METRICS.map((metric) => {
    const component = series[metric.type]?.components?.find((item) => item.key === metric.component)
    const points = (component?.points ?? []).flatMap((point): DayPoint[] => {
      const day = dayOf(point.t)
      if (!isDay(day) || !inPeriod(day, period) || !Number.isFinite(point.v) || !Number.isFinite(point.n) || point.n <= 0) return []
      return [{ day, mean: point.v, low: point.min ?? point.v, high: point.max ?? point.v, count: point.n }]
    }).sort((a, b) => a.day.localeCompare(b.day))
    return [metric.key, points]
  })) as DailyMetrics
}

export function stats(points: DayPoint[]) {
  if (points.length === 0) return null
  const n = points.reduce((sum, point) => sum + point.count, 0)
  return {
    mean: points.reduce((sum, point) => sum + point.mean * point.count, 0) / n,
    low: Math.min(...points.map((point) => point.low)),
    high: Math.max(...points.map((point) => point.high)),
    count: n,
    days: new Set(points.map((point) => point.day)).size,
  }
}

export function groupEcg(exams: EcgTrend[]): Map<string, EcgTrend[]> {
  const byDay = new Map<string, EcgTrend[]>()
  for (const exam of exams) {
    const list = byDay.get(exam.performedOn) ?? []
    list.push(exam)
    byDay.set(exam.performedOn, list)
  }
  return byDay
}
