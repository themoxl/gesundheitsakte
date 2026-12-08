/**
 * Small shared pieces of the pharmacy module: state and owner badges, amounts, expiry conversion for the
 * month/day inputs, write access, error texts. Record only: the app never says whether a package is usable.
 */
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ApiError, errorMessage } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatDate, formatNumber } from '@/core/format'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { Badge, PersonBadge, type Tone } from '@/core/ui'
import { formatExpiry } from '@/modules/medications/shared'
import type { ExpiryPrecision, ExpiryState, ItemStatus, PharmacyItem } from './api'

export const STATE_TONES: Record<ExpiryState, Tone> = {
  expired: 'danger',
  soon: 'warn',
  ok: 'ok',
  unknown: 'neutral',
}

const STATE_SYMBOLS: Record<ExpiryState, string> = {
  expired: '!',
  soon: '◷',
  ok: '✓',
  unknown: '–',
}

/** Expiry state with text (never colour only, docs/design.md §1). */
export function StateBadge({ state }: { state: ExpiryState }) {
  const { t } = useTranslation('pharmacy')
  return (
    <Badge tone={STATE_TONES[state]} className="pha-state">
      <span aria-hidden="true">{STATE_SYMBOLS[state]}</span> {t(`states.${state}`)}
    </Badge>
  )
}

export function StatusBadge({ status }: { status: ItemStatus }) {
  const { t } = useTranslation('pharmacy')
  if (status === 'in_stock') return null
  return (
    <Badge tone="neutral" className="pha-status">
      {t(`status.${status}`)}
    </Badge>
  )
}

/** Person items: person chip; household items: neutral "Haushalt" badge. */
export function OwnerBadge({ personId, persons }: { personId: string | null; persons: Person[] }) {
  const { t } = useTranslation('pharmacy')
  if (!personId) {
    return (
      <Badge tone="neutral" className="pha-household">
        {t('owner.household')}
      </Badge>
    )
  }
  const person = persons.find((p) => p.id === personId)
  return <PersonBadge name={person?.displayName ?? t('owner.unknownPerson')} color={person?.color} />
}

/** "03/2027" or the localised day. */
export const expiryText = (item: Pick<PharmacyItem, 'expiry' | 'expiryPrecision'>) =>
  formatExpiry(item.expiry, item.expiryPrecision)

/** "nach Anbruch bis 12.04.2027" when the period after opening ends before the printed date. */
export function openedUntilText(item: PharmacyItem, t: TFunction): string | null {
  if (item.expirySource !== 'opened' || !item.effectiveExpiry) return null
  return t('pharmacy:expiry.openedUntil', { date: formatDate(item.effectiveExpiry) })
}

/** "12 / 20 Stück", "20 Stück" or "–". */
export function amountText(item: Pick<PharmacyItem, 'quantity' | 'remaining' | 'unit'>): string {
  const { quantity, remaining, unit } = item
  if (remaining !== null && quantity !== null) return `${formatNumber(remaining)} / ${formatNumber(quantity)} ${unit}`
  if (remaining !== null) return `${formatNumber(remaining)} ${unit}`
  if (quantity !== null) return `${formatNumber(quantity)} ${unit}`
  return '–'
}

/** Value of the expiry input -> ISO date for the API (`YYYY-MM` -> first of month; the backend stores the month end). */
export function toApiExpiry(precision: ExpiryPrecision, value: string): string | null {
  const text = value.trim()
  if (precision === 'month') {
    const match = /^(\d{4})-(\d{2})/.exec(text)
    return match ? `${match[1]}-${match[2]}-01` : null
  }
  return /^\d{4}-\d{2}-\d{2}$/.test(text) ? text : null
}

/** ISO date from the API -> value of the expiry input. */
export function fromApiExpiry(precision: ExpiryPrecision, iso: string | null | undefined): string {
  if (!iso) return ''
  return precision === 'month' ? iso.slice(0, 7) : iso.slice(0, 10)
}

/** Text field -> number: '' = null, invalid = undefined. Accepts a decimal comma. */
export function parseAmount(text: string): number | null | undefined {
  const trimmed = text.trim()
  if (!trimmed) return null
  const value = Number(trimmed.replace(',', '.'))
  return Number.isFinite(value) && value >= 0 ? value : undefined
}

export const amountInput = (value: number | null | undefined) => (value === null || value === undefined ? '' : String(value))

/**
 * Write access as enforced by the backend (pharmacy/README.md): person items need write access to the person;
 * household items need admin or write access to at least one person.
 */
export function useWriteAccess() {
  const { isAdmin } = useAuth()
  const { persons } = useActivePerson()
  const writablePersons = persons.filter((p) => p.canWrite)
  const household = isAdmin || writablePersons.length > 0
  const canWrite = (personId: string | null) =>
    personId === null ? household : (persons.find((p) => p.id === personId)?.canWrite ?? false)
  return { household, writablePersons, canWrite, any: household }
}

/** Error text: module-specific codes first (`pharmacy:errors.<code>`), then the common fallback. */
export function pharmacyError(error: unknown, t: TFunction): string {
  const fallback = errorMessage(error, t)
  if (error instanceof ApiError) return t(`pharmacy:errors.${error.code}`, { defaultValue: fallback })
  return fallback
}
