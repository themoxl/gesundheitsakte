import { api, unwrap, type Schemas } from '@/core/api'
import { dayOf, inPeriod, isDay, shiftDay, type DatePeriod } from './model'

export type JournalEvent = Schemas['JournalEventRead']

/** Local calendar boundaries, including for days with 23 or 25 hours. */
export function journalPeriodBounds(period: DatePeriod): { start: string; end: string } {
  return {
    start: new Date(`${period.from}T00:00:00`).toISOString(),
    end: new Date(`${shiftDay(period.to, 1)}T00:00:00`).toISOString(),
  }
}

/** A chart selection denotes whole calendar days, not an invented measurement time. */
export function journalCreateLink(period: DatePeriod): string {
  const { start, end } = journalPeriodBounds(period)
  return `/journal?${new URLSearchParams({ new: '1', start, end })}`
}

export function journalEventLink(id: string): string {
  return `/journal?${new URLSearchParams({ event: id })}`
}

export function orderedDays(first: string, last: string): DatePeriod {
  return first <= last ? { from: first, to: last } : { from: last, to: first }
}

export function loadJournalEvents(personId: string, period: DatePeriod) {
  return unwrap(api.GET('/api/v1/journal/events', { params: { query: { person_id: personId, ...journalPeriodBounds(period), limit: 5000 } } }))
}

export interface JournalSpan extends DatePeriod { interval: boolean }

/** Map an actual event to inclusive local calendar days. An interval ending at midnight does not extend into the next day. */
export function journalSpan(event: JournalEvent): JournalSpan | null {
  const start = Date.parse(event.startAt)
  const end = event.endAt == null ? start : Date.parse(event.endAt)
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null
  const first = dayOf(event.startAt)
  const last = end === start ? first : dayOf(new Date(end - 1).toISOString())
  if (!isDay(first) || !isDay(last)) return null
  return { from: first, to: last, interval: end > start }
}

function clipSpan(span: JournalSpan, period: DatePeriod): JournalSpan | null {
  const from = span.from < period.from ? period.from : span.from
  const to = span.to > period.to ? period.to : span.to
  return from <= to ? { from, to, interval: span.interval } : null
}

export function eventsInPeriod(events: JournalEvent[], personId: string, period: DatePeriod): JournalEvent[] {
  return events.filter((event) => {
    if (event.personId !== personId) return false
    const span = journalSpan(event)
    return span !== null && clipSpan(span, period) !== null
  })
}

export function groupJournalDays(events: JournalEvent[], period: DatePeriod): Map<string, JournalEvent[]> {
  const byDay = new Map<string, JournalEvent[]>()
  const sorted = [...events].sort((a, b) => Date.parse(a.startAt) - Date.parse(b.startAt) || a.id.localeCompare(b.id))
  for (const event of sorted) {
    const span = journalSpan(event)
    const clipped = span && clipSpan(span, period)
    if (!clipped) continue
    for (let day = clipped.from; day <= clipped.to && inPeriod(day, period); day = shiftDay(day, 1)) {
      const active = byDay.get(day) ?? []
      active.push(event)
      byDay.set(day, active)
    }
  }
  return byDay
}

/** Merge day-level shading to one band per contiguous interval of coverage, even with many overlapping imports. */
export function journalRangeBands(events: JournalEvent[], period: DatePeriod): DatePeriod[] {
  const spans = events.flatMap((event) => {
    const span = journalSpan(event)
    const clipped = span?.interval ? clipSpan(span, period) : null
    return clipped ? [{ from: clipped.from, to: clipped.to }] : []
  }).sort((a, b) => a.from.localeCompare(b.from))
  const bands: DatePeriod[] = []
  for (const span of spans) {
    const previous = bands.at(-1)
    if (previous && span.from <= shiftDay(previous.to, 1)) {
      if (span.to > previous.to) previous.to = span.to
    } else bands.push({ ...span })
  }
  return bands
}
