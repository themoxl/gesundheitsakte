/** Small display helpers shared by medications and pharmacy. */
import { formatDate } from '@/core/format'

/** Expiry with month precision as `03/2027`, otherwise the localised date. */
export function formatExpiry(value: string | null | undefined, precision: string | null | undefined): string {
  if (!value) return '–'
  if (precision === 'month') {
    const [year, month] = value.split('-')
    return `${month}/${year}`
  }
  return formatDate(value)
}

/** PZN with its usual prefix (`PZN 01234562`). */
export function formatPzn(pzn: string | null | undefined): string {
  return pzn ? `PZN ${pzn}` : '–'
}
