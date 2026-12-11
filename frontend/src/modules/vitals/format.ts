/** Formatting helpers of the vitals module (units, values, sources, local datetime inputs). */
import type { TFunction } from 'i18next'
import { formatNumber } from '@/core/format'
import type { Measurement, VitalSlug } from './api'

const UNIT_DISPLAY: Record<string, string> = {
  'mm[Hg]': 'mmHg',
  Cel: '°C',
  '[degF]': '°F',
  'kg/m2': 'kg/m²',
  '/min': '/min',
  '[lb_av]': 'lb',
  '[in_i]': 'in',
}

export const displayUnit = (unit: string | null | undefined): string => (unit ? (UNIT_DISPLAY[unit] ?? unit) : '')

/** Decimals per type (catalog `decimals`; kept here so tables need no extra request). */
export const DECIMALS: Record<VitalSlug, number> = {
  bp: 0,
  pulse: 0,
  resting_pulse: 0,
  temperature: 1,
  weight: 1,
  spo2: 0,
  respiratory_rate: 0,
  height: 1,
  bmi: 1,
}

/** Canonical display unit per type. */
export const TYPE_UNIT: Record<VitalSlug, string> = {
  bp: 'mmHg',
  pulse: '/min',
  resting_pulse: '/min',
  temperature: '°C',
  weight: 'kg',
  spo2: '%',
  respiratory_rate: '/min',
  height: 'cm',
  bmi: 'kg/m²',
}

export function formatValue(value: number | null | undefined, slug: VitalSlug): string {
  return formatNumber(value ?? null, value === null || value === undefined ? undefined : DECIMALS[slug])
}

/** "128/82" (blood pressure) or "72,4" - without unit. */
export function measurementValue(m: Pick<Measurement, 'type' | 'values'>): string {
  const slug = m.type as VitalSlug
  if (slug === 'bp') {
    const sys = m.values.systolic
    const dia = m.values.diastolic
    return `${formatValue(sys, 'bp')}/${formatValue(dia, 'bp')}`
  }
  return formatValue(m.values.value, slug)
}

/** "128/82 mmHg · Puls 64" / "72,4 kg" */
export function measurementText(m: Pick<Measurement, 'type' | 'values'>, t: TFunction): string {
  const slug = m.type as VitalSlug
  const base = `${measurementValue(m)} ${TYPE_UNIT[slug] ?? ''}`.trim()
  if (slug === 'bp' && m.values.pulse !== null && m.values.pulse !== undefined) {
    return `${base} · ${t('vitals:components.pulse')} ${formatValue(m.values.pulse, 'pulse')}`
  }
  return base
}

/** Human label for the `source` column: manual, table import, Apple Health, integration token name. */
export function sourceLabel(source: string, t: TFunction): string {
  if (source === 'manual') return t('vitals:source.manual')
  if (source === 'csv') return t('vitals:source.csv')
  if (source === 'document') return t('vitals:source.document')
  if (source === 'integration:apple-health') return t('vitals:source.appleHealth')
  if (source.startsWith('integration:')) return t('vitals:source.integration', { name: source.slice('integration:'.length) })
  return source
}

const pad = (n: number) => String(n).padStart(2, '0')

/** `YYYY-MM-DDTHH:mm` in local time for `<input type="datetime-local">`. */
export function toLocalInput(value: Date | string = new Date()): string {
  const date = typeof value === 'string' ? new Date(value) : value
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Local datetime-input value -> ISO string (UTC). Empty or invalid -> now. */
export function fromLocalInput(value: string): string {
  const date = value ? new Date(value) : new Date()
  return (Number.isNaN(date.getTime()) ? new Date() : date).toISOString()
}

/** "vor 3 Tagen" / "vor 5 Stunden" / "gerade eben" - elapsed time since a measurement (a fact). */
export function formatAgo(iso: string, t: TFunction, now: number = Date.now()): string {
  const minutes = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60_000))
  if (minutes >= 1440) return t('vitals:ago.days', { count: Math.floor(minutes / 1440) })
  if (minutes >= 60) return t('vitals:ago.hours', { count: Math.floor(minutes / 60) })
  if (minutes >= 1) return t('vitals:ago.minutes', { count: minutes })
  return t('vitals:ago.now')
}

/** Local calendar range including today (DST-safe), `null` for "all". */
export function rangeStart(days: number | null, now: Date = new Date()): string | null {
  if (days === null) return null
  const date = new Date(now)
  date.setDate(date.getDate() - Math.max(0, days - 1))
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}
