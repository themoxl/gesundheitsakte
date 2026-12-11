/**
 * Small UI pieces of the medications module: schedule text, status and reach badges, error texts.
 * Record only: shows what was prescribed and simple arithmetic ("Reichweite"), never advice.
 */
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ApiError, errorMessage } from '@/core/api'
import { formatDate, formatNumber } from '@/core/format'
import { Badge, type Tone } from '@/core/ui'
import type { DoseSchedule, MedicationStatus, Reach } from './api'

/** `1-0-1-0 Stück (montags)` / free text as written. */
export function scheduleText(schedule: DoseSchedule | null | undefined, t: TFunction): string {
  if (!schedule) return ''
  if (schedule.kind === 'text') return schedule.text ?? ''
  const unit = schedule.unit ? ` ${schedule.unit}` : ''
  const weekday = schedule.weekday ? ` (${t(`medications:weekdays.${schedule.weekday}`)})` : ''
  return `${schedule.label}${unit}${weekday}`
}

const DAY_SLOTS = ['morning', 'midday', 'evening', 'night'] as const

/** Use the literal prescription values; missing fields are not interpreted as zero. */
export function hasRecordedDose(value: string | null | undefined): boolean {
  return !!value?.trim() && !/^0(?:[.,]0+)?$/.test(value.trim())
}

/** A readable daily schedule; the original shorthand and unit remain visible below. */
export function ScheduleDisplay({ schedule, compact = false }: { schedule: DoseSchedule; compact?: boolean }) {
  const { t } = useTranslation('medications')
  if (schedule.kind === 'text') return <span>{scheduleText(schedule, t)}</span>
  return (
    <div className={`med-dose-summary${compact ? ' compact' : ''}`} role="group" aria-label={t('fields.schedule')}>
      <div className="med-dose-grid">
        {DAY_SLOTS.map((slot) => (
          <div className="med-dose-slot" key={slot} data-dose={hasRecordedDose(schedule[slot]) || undefined}>
            <span className="med-dose-label">{t(`fields.${slot}`)}</span>
            <strong className="med-dose-number" title={schedule[slot] == null ? t('scheduleDisplay.notRecorded') : undefined}>
              {schedule[slot] ?? <span aria-label={t('scheduleDisplay.notRecorded')}>–</span>}
            </strong>
          </div>
        ))}
      </div>
      <span className="med-dose-caption mono muted small">{scheduleText(schedule, t)}</span>
    </div>
  )
}

const STATUS_TONES: Record<MedicationStatus, Tone> = { active: 'ok', paused: 'neutral', stopped: 'neutral' }

export function StatusBadge({ status }: { status: MedicationStatus }) {
  const { t } = useTranslation('medications')
  return (
    <Badge tone={STATUS_TONES[status]} className="med-status">
      {t(`status.${status}`)}
    </Badge>
  )
}

/** Reach as short text; `warn` when the "Rezept holen bis" date is today or earlier. */
export function ReachBadge({ reach }: { reach: Reach | null | undefined }) {
  const { t } = useTranslation('medications')
  if (!reach || reach.status === 'inactive' || reach.status === 'as_needed') return <span className="muted">–</span>
  if (reach.status !== 'ok' || !reach.reachUntil) return <span className="muted small">{t(`reach.${reach.status}`)}</span>
  const today = new Date().toISOString().slice(0, 10)
  const due = !!reach.reorderBy && reach.reorderBy <= today
  return (
    <Badge tone={due ? 'warn' : 'neutral'} title={reach.reorderBy ? t('reach.reorder', { date: formatDate(reach.reorderBy) }) : undefined}>
      {t('reach.ok', { date: formatDate(reach.reachUntil) })}
    </Badge>
  )
}

export function reachDetail(reach: Reach, t: TFunction): string {
  return t('medications:reach.detail', {
    stock: formatNumber(reach.stock ?? 0),
    unit: reach.unit ?? '',
    counted: formatDate(reach.countedOn),
    daily: formatNumber(Math.round((reach.dailyAmount ?? 0) * 100) / 100),
  })
}

/** Error text: module-specific code first (`medications:errors.<code>`), then the common text. */
export function medicationError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const key = `medications:errors.${error.code}`
    const text = t(key, { defaultValue: '' })
    if (text) return text
  }
  return errorMessage(error, t)
}
