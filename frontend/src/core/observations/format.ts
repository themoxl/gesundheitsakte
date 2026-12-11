/**
 * Display helpers for measured values (labs and vitals share the core observation table):
 * UCUM -> readable unit, value with comparator, reference range as recorded with the value.
 * Used by the labs module and by the body view; pure functions, no judgement of values.
 */
import { formatNumber } from '@/core/format'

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
  /** open or closed end of a one-sided interval, as recorded (``<``, ``<=``, ``>``, ``>=``) */
  refComparator?: string | null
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
