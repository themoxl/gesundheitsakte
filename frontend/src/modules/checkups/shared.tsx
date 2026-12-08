/**
 * Small shared pieces of the checkups module: localized catalog texts, precision-aware dates, state badge.
 * Record only: "due" is a warn tone with text and symbol, never red (docs/design.md, brief).
 */
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ApiError, errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { Badge, type Tone } from '@/core/ui'
import type { CheckupEntry, CheckupRule, CheckupState, LocalizedText, Precision, RuleStatus } from './api'

export function localized(text: LocalizedText | null | undefined, lang: string): string {
  if (!text) return ''
  return lang.startsWith('en') ? text.en : text.de
}

/** `12.05.2023` (day) · `05/2023` (month) · `2023` (year). */
export function formatPrecise(iso: string | null | undefined, precision: Precision = 'day'): string {
  if (!iso) return '–'
  if (precision === 'year') return iso.slice(0, 4)
  if (precision === 'month') return `${iso.slice(5, 7)}/${iso.slice(0, 4)}`
  return formatDate(iso)
}

const TONES: Record<CheckupState, Tone> = {
  due: 'warn',
  due_soon: 'warn',
  ok: 'ok',
  done_once: 'ok',
  not_yet: 'neutral',
  not_applicable: 'neutral',
}
const SYMBOLS: Record<CheckupState, string> = {
  due: '!',
  due_soon: '◷',
  ok: '✓',
  done_once: '✓',
  not_yet: '…',
  not_applicable: '–',
}

export function StateBadge({ state }: { state: CheckupState }) {
  const { t } = useTranslation('checkups')
  return (
    <Badge tone={TONES[state]} className="chk-state">
      <span aria-hidden="true">{SYMBOLS[state]}</span> {t(`states.${state}`)}
    </Badge>
  )
}

/** "fällig seit 01/2025", "Zeitraum bis 08.01.2027", "ab 05/2026", "wieder ab 01/2027" or the reason. */
export function dueText(status: RuleStatus, t: TFunction): string {
  const next = status.nextDue ? formatPrecise(status.nextDue, status.nextDuePrecision) : null
  const until = status.dueUntil ? formatDate(status.dueUntil) : null
  switch (status.state) {
    case 'due':
      if ((status.reasonCode === 'window_open' || status.reasonCode === 'tolerance_open') && until) {
        return t('checkups:due.until', { date: until })
      }
      return next ? t('checkups:due.since', { date: next }) : t('checkups:states.due')
    case 'due_soon':
    case 'not_yet':
      return next ? t('checkups:due.from', { date: next }) : t(`checkups:states.${status.state}`)
    case 'ok':
      return next ? t('checkups:due.next', { date: next }) : t(`checkups:reasons.${status.reasonCode}`)
    case 'done_once':
      return t(`checkups:reasons.${status.reasonCode}`)
    default:
      return t(`checkups:reasons.${status.reasonCode}`, { defaultValue: status.reasonCode })
  }
}

export function intervalText(rule: CheckupRule, t: TFunction): string {
  const { interval } = rule
  if (interval.type === 'every_n_years') {
    return interval.maxCount
      ? t('checkups:interval.every_n_years_max', { years: interval.years, count: interval.maxCount })
      : t('checkups:interval.every_n_years', { years: interval.years })
  }
  if (interval.type === 'calendar_year_gap') return t('checkups:interval.calendar_year_gap', { years: interval.calendarYears })
  return t(`checkups:interval.${interval.type}`)
}

export function ageText(rule: CheckupRule, t: TFunction, lang: string): string {
  if (rule.window) return localized(rule.window.label, lang) || t('checkups:interval.child_window')
  const age = rule.age
  if (!age || (age.min === null && age.max === null)) return t('checkups:age.any')
  if (age.min !== null && age.max !== null) return t('checkups:age.range', { min: age.min, max: age.max })
  if (age.min !== null) return t('checkups:age.from', { min: age.min })
  return t('checkups:age.to', { max: age.max })
}

export function entryLabel(entry: CheckupEntry, rules: Map<string, CheckupRule>, lang: string): string {
  if (entry.title) return entry.title
  const rule = entry.ruleId ? rules.get(entry.ruleId) : undefined
  return rule ? localized(rule.names, lang) : entry.ruleId ?? '–'
}

/** Error text: module-specific codes first (`checkups:errors.<code>`), then the common fallback. */
export function checkupError(error: unknown, t: TFunction): string {
  const fallback = errorMessage(error, t)
  if (error instanceof ApiError) return t(`checkups:errors.${error.code}`, { defaultValue: fallback })
  return fallback
}

/** Convert the form value of a precision-specific date input to the ISO `doneOn`. */
export function toDoneOn(precision: Precision, value: string): string | null {
  if (precision === 'year') return /^\d{4}$/.test(value) ? `${value}-01-01` : null
  if (precision === 'month') return /^\d{4}-\d{2}$/.test(value) ? `${value}-01` : null
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null
}

/** Inverse of `toDoneOn` (and conversion between precisions). */
export function fromIso(precision: Precision, iso: string): string {
  if (!iso) return ''
  if (precision === 'year') return iso.slice(0, 4)
  if (precision === 'month') return iso.length >= 7 ? iso.slice(0, 7) : `${iso.slice(0, 4)}-01`
  if (iso.length === 4) return `${iso}-01-01`
  if (iso.length === 7) return `${iso}-01`
  return iso
}
