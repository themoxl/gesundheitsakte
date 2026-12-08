/** Reminders API helpers: types, query keys, counts hook (also used by the nav badge), date helpers. */
import { useQuery } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api, ApiError, errorMessage, unwrap, type Schemas } from '@/core/api'

export type Reminder = Schemas['ReminderRead']
export type ReminderStatus = Reminder['status']
export type ReminderView = 'open' | 'due_soon' | 'overdue' | 'snoozed' | 'done' | 'dismissed'
export type ReminderCounts = Schemas['ReminderCounts']

export const VIEWS: ReminderView[] = ['open', 'due_soon', 'overdue', 'snoozed', 'done', 'dismissed']
export const DEFAULT_DUE_SOON_DAYS = 14

/** Repeat options for manual reminders (RFC 5545 RRULE without the `RRULE:` prefix). */
export const REPEAT_OPTIONS = [
  { id: 'none', rrule: null },
  { id: 'monthly', rrule: 'FREQ=MONTHLY' },
  { id: 'halfYearly', rrule: 'FREQ=MONTHLY;INTERVAL=6' },
  { id: 'yearly', rrule: 'FREQ=YEARLY' },
] as const
export type RepeatId = (typeof REPEAT_OPTIONS)[number]['id']

export function repeatIdOf(rrule: string | null | undefined): RepeatId | 'custom' {
  if (!rrule) return 'none'
  const found = REPEAT_OPTIONS.find((o) => o.rrule === rrule.toUpperCase())
  return found ? found.id : 'custom'
}

export const reminderKeys = {
  all: ['reminders'] as const,
  counts: (personId: string | null) => ['reminders', 'counts', personId] as const,
  list: (personId: string | null, view: string) => ['reminders', 'list', personId, view] as const,
  detail: (id: string) => ['reminders', 'detail', id] as const,
  due: (personId: string | null) => ['reminders', 'due', personId] as const,
  calendarTokens: ['reminders', 'calendar-tokens'] as const,
  notify: ['reminders', 'notify-settings'] as const,
  channels: ['reminders', 'channels'] as const,
}

const ZERO: ReminderCounts = { open: 0, dueSoon: 0, overdue: 0, snoozed: 0, done: 0, dismissed: 0, dueSoonDays: DEFAULT_DUE_SOON_DAYS }

/** Normalises whatever the server (or a test double) returned into complete counts. */
export function normalizeCounts(raw: unknown): ReminderCounts {
  const value = (raw ?? {}) as Partial<Record<keyof ReminderCounts, unknown>>
  const num = (key: keyof ReminderCounts) => (typeof value[key] === 'number' ? (value[key] as number) : ZERO[key])
  return {
    open: num('open'),
    dueSoon: num('dueSoon'),
    overdue: num('overdue'),
    snoozed: num('snoozed'),
    done: num('done'),
    dismissed: num('dismissed'),
    dueSoonDays: num('dueSoonDays') || DEFAULT_DUE_SOON_DAYS,
  }
}

export function useReminderCounts(personId: string | null, enabled = true) {
  return useQuery({
    queryKey: reminderKeys.counts(personId),
    queryFn: async () =>
      normalizeCounts(await unwrap(api.GET('/api/v1/reminders/counts', { params: { query: { person_id: personId ?? undefined } } }))),
    staleTime: 60_000,
    enabled,
  })
}

export function countFor(counts: ReminderCounts | undefined, view: ReminderView): number {
  if (!counts) return 0
  return view === 'due_soon' ? counts.dueSoon : counts[view]
}

/** Safe list items (a test double may answer with another shape). */
export function itemsOf<T>(page: { items?: T[] } | undefined | null): T[] {
  return Array.isArray(page?.items) ? page.items : []
}

export const isOverdue = (reminder: Pick<Reminder, 'status' | 'dueAt'>, now = Date.now()) =>
  reminder.status === 'open' && new Date(reminder.dueAt).getTime() < now

/** `YYYY-MM-DD` (local) -> ISO timestamp at 09:00 local time. */
export function dateToIso(day: string, hour = 9): string {
  const [y, m, d] = day.split('-').map(Number)
  return new Date(y, (m ?? 1) - 1, d ?? 1, hour, 0, 0).toISOString()
}

/** ISO timestamp -> local `YYYY-MM-DD`. */
export function isoToDate(iso: string): string {
  const date = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export type SnoozePreset = 'tomorrow' | 'week' | 'month'

/** Snooze target at 08:00 local time. */
export function snoozeUntil(preset: SnoozePreset, now = new Date()): string {
  const date = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 8, 0, 0)
  if (preset === 'tomorrow') date.setDate(date.getDate() + 1)
  else if (preset === 'week') date.setDate(date.getDate() + 7)
  else date.setMonth(date.getMonth() + 1)
  return date.toISOString()
}

export const inDays = (days: number, now = Date.now()) => new Date(now + days * 86_400_000).toISOString()

/** Error text: `reminders:errors.<code>` first, then the common error texts. */
export function reminderError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const own = t(`reminders:errors.${error.code}`, { defaultValue: '' })
    if (own) return own
  }
  return errorMessage(error, t)
}
