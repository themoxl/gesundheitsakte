/** Display helpers of the labs module. Unit, value and reference formatting is shared with the body view
 * and lives in the core (``@/core/observations/format``); it is re-exported here for the module's own files. */
import { uiLocale } from '@/core/i18n'
import { formatLabNumber } from '@/core/observations/format'
import type { MatrixCell } from './api'

export {
  formatLabNumber,
  formatRange,
  formatValue,
  formatValueWithUnit,
  rangeLabel,
  unitLabel,
  type RangeLike,
  type ValueLike,
} from '@/core/observations/format'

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
