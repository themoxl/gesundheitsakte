/** Display helpers for lab values (UCUM -> readable unit, value with comparator, printed reference range). */
import { formatNumber } from '@/core/format'
import { uiLocale } from '@/core/i18n'
import type { MatrixCell } from './api'

const UNIT_LABELS: Record<string, string> = {
  '10*3/uL': 'Tsd/µl',
  '10*6/uL': 'Mio/µl',
  '10*9/L': 'G/l',
  '10*12/L': 'T/l',
  'u[IU]/mL': 'µU/ml',
  'm[IU]/L': 'mU/l',
  'm[IU]/mL': 'mU/ml',
  '[IU]/mL': 'U/ml',
  '[IU]/L': 'U/l',
  'k[IU]/L': 'kU/l',
  'ug/dL': 'µg/dl',
  'ug/L': 'µg/l',
  'umol/L': 'µmol/l',
  'mL/min/{1.73_m2}': 'ml/min/1,73 m²',
  '[pH]': '',
  '1': '',
}

/** UCUM -> label shown in the UI (``10*3/uL`` -> ``Tsd/µl``; dimensionless -> empty). */
export function unitLabel(unit: string | null | undefined): string {
  if (!unit) return ''
  return UNIT_LABELS[unit] ?? unit
}

/** Number with sensible precision: given decimals, else as stored (max. 3 fraction digits). */
export function formatLabNumber(value: number, decimals?: number | null): string {
  if (decimals !== undefined && decimals !== null) {
    // keep more digits when the value has them (e.g. 0,05 with decimals 1)
    const needed = Math.max(decimals, fractionDigits(value))
    return formatNumber(value, Math.min(needed, 4))
  }
  return formatNumber(Math.round(value * 1000) / 1000)
}

function fractionDigits(value: number): number {
  const text = String(Math.round(value * 10000) / 10000)
  const dot = text.indexOf('.')
  return dot === -1 ? 0 : text.length - dot - 1
}

export interface ValueLike {
  valueNum: number | null
  comparator?: string | null
  valueText?: string | null
  unit?: string | null
}

/** ``<0,5``, ``13,1``, ``negativ`` (without unit). */
export function formatValue(value: ValueLike, decimals?: number | null): string {
  if (value.valueNum === null || value.valueNum === undefined) return value.valueText ?? '–'
  return `${value.comparator ?? ''}${formatLabNumber(value.valueNum, decimals)}`
}

/** Value plus unit label: ``13,1 g/dL``. */
export function formatValueWithUnit(value: ValueLike, decimals?: number | null): string {
  const text = formatValue(value, decimals)
  const unit = unitLabel(value.unit)
  return unit && value.valueNum !== null ? `${text} ${unit}` : text
}

export interface RangeLike {
  refLow: number | null
  refHigh: number | null
  refText?: string | null
  refComparator?: MatrixCell['refComparator']
}

export function rangeLabel(range: RangeLike, fmt: (value: number) => string): string | null {
  if (range.refLow !== null && range.refHigh !== null) return `${fmt(range.refLow)}–${fmt(range.refHigh)}`
  if (range.refHigh !== null) return `${range.refComparator === '<' ? '<' : '≤'} ${fmt(range.refHigh)}`
  if (range.refLow !== null) return `${range.refComparator === '>' ? '>' : '≥'} ${fmt(range.refLow)}`
  return range.refText ?? null
}

/** Numeric bounds use the measurement's display unit. Unparsed reference text stays as printed. */
export function formatRange(range: RangeLike & { unit?: string | null }, decimals?: number | null): string | null {
  const label = rangeLabel(range, (v) => formatLabNumber(v, decimals))
  const unit = unitLabel(range.unit)
  return label && unit && (range.refLow !== null || range.refHigh !== null) ? `${label} ${unit}` : label
}

export type ReferenceStatus = MatrixCell['referenceStatus']

export const referenceMessage = {
  within: 'flag.inRange',
  above: 'flag.above',
  below: 'flag.below',
  different: 'flag.qualitative',
  unknown: 'flag.unknown',
  no_reference: 'details.noReference',
} as const

/** The server evaluates the source measurement before unit conversion and rounding. */
export function referenceStatus(value: { referenceStatus?: ReferenceStatus; out?: string | null }): ReferenceStatus {
  if (value.referenceStatus) return value.referenceStatus
  if (value.out === 'H') return 'above'
  if (value.out === 'L') return 'below'
  if (value.out === '!') return 'different'
  return 'unknown'
}

/** Signed difference (``+0,6`` / ``−1,2``), no judgement. */
export function formatDelta(delta: number, decimals?: number | null): string {
  if (delta === 0) return formatLabNumber(0, decimals)
  const text = formatLabNumber(Math.abs(delta), decimals)
  return delta > 0 ? `+${text}` : `−${text}`
}

/** Compact column date in the UI locale with a two-digit year (``12.03.26``). */
export function formatShortDate(day: string): string {
  return new Intl.DateTimeFormat(uiLocale(), { day: '2-digit', month: '2-digit', year: '2-digit' }).format(new Date(`${day}T12:00:00`))
}

/** Search key: lower case without diacritics, ``ß`` as ``ss`` (``Gesamteiweiß`` matches ``eiweiss``). */
export function searchKey(text: string): string {
  return text.normalize('NFD').replace(/\p{Diacritic}/gu, '').replace(/ß/g, 'ss').toLocaleLowerCase('de')
}

/** Date `n` years before today as YYYY-MM-DD (range filter). */
export function yearsAgoIso(years: number, today: Date = new Date()): string {
  const d = new Date(today.getFullYear() - years, today.getMonth(), today.getDate())
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
