/** Journal overlays are recorded intervals/instants, not additional vital measurements. */
import { api, unwrap, type Schemas } from '@/core/api'

/** Only metadata needed for displaying an event on measurement charts. */
export type JournalEvent = Pick<Schemas['JournalEventRead'], 'id' | 'personId' | 'kind' | 'title' | 'startAt' | 'endAt' | 'source'>

export interface EventWindow { start?: string; end?: string }
export interface EventRange { startAt: string; endAt: string | null }
export interface EventDraft { start: string; end: string; startExact?: string; endExact?: string }

export const MAX_OVERLAY_EVENTS = 300
const PAGE_SIZE = 5000

/** Local day boundaries, matching the vital series query (end exclusive, DST-safe). */
export function journalWindow(from: string | null, to: string | null): EventWindow {
  const start = from ? new Date(`${from}T00:00:00`) : null
  const end = to ? new Date(`${to}T00:00:00`) : null
  if (end) end.setDate(end.getDate() + 1)
  return {
    start: start && Number.isFinite(start.getTime()) ? start.toISOString() : undefined,
    end: end && Number.isFinite(end.getTime()) ? end.toISOString() : undefined,
  }
}

export const listJournalEvents = (personId: string, window: EventWindow) =>
  unwrap(api.GET('/api/v1/journal/events', { params: { query: { person_id: personId, limit: PAGE_SIZE, start: window.start, end: window.end } } }))

/** Defensive person/window checks even if an old response or another person's data is delivered. */
export function visibleJournalEvents(events: JournalEvent[], personId: string, window: EventWindow): JournalEvent[] {
  const from = window.start ? Date.parse(window.start) : -Infinity
  const to = window.end ? Date.parse(window.end) : Infinity
  return events.filter((event) => {
    if (event.personId !== personId) return false
    const start = Date.parse(event.startAt)
    const end = event.endAt ? Date.parse(event.endAt) : start
    if (!Number.isFinite(start) || !Number.isFinite(end) || end < start || start >= to) return false
    return start === end ? start >= from : end > from
  }).sort((a, b) => Date.parse(b.startAt) - Date.parse(a.startAt))
}

export function eventContainsAt(event: EventRange, at: string): boolean {
  const start = Date.parse(event.startAt)
  const end = event.endAt ? Date.parse(event.endAt) : start
  const instant = Date.parse(at)
  return start === end ? instant === start : instant >= start && instant < end
}

/** Clip an interval to the chart, without changing its stored start/end. No artificial durations for points. */
export function clipEventRange(range: EventRange, from?: number, to?: number): { start: number; end: number | null } | null {
  const start = Date.parse(range.startAt)
  const end = range.endAt ? Date.parse(range.endAt) : start
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null
  const low = from ?? -Infinity
  const high = to ?? Infinity
  if (start === end) return start >= low && start <= high ? { start, end: null } : null
  const clippedStart = Math.max(start, low)
  const clippedEnd = Math.min(end, high)
  return clippedStart < clippedEnd ? { start: clippedStart, end: clippedEnd } : null
}

export const journalEventUrl = (id: string) => `/journal?${new URLSearchParams({ event: id })}`

export function journalCreateUrl(range: EventRange) {
  const params = new URLSearchParams({ new: '1', start: range.startAt })
  if (range.endAt) params.set('end', range.endAt)
  return `/journal?${params}`
}

const pad = (n: number) => String(n).padStart(2, '0')

/** Keep the actual time/seconds selected on the chart; avoid rounding measurements into buckets. */
export function journalLocalInput(iso: string): string {
  const date = new Date(iso)
  if (!Number.isFinite(date.getTime())) return ''
  const base = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  return date.getMilliseconds() ? `${base}.${String(date.getMilliseconds()).padStart(3, '0')}` : base
}

export function journalInputIso(input: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?$/.test(input)) return null
  const date = new Date(input)
  // Detect invalid dates and times (incl. a non-existent local DST time), never fall back to "now".
  if (!Number.isFinite(date.getTime())) return null
  const normal = journalLocalInput(date.toISOString())
  if (normal.slice(0, Math.min(19, input.length)) !== input.slice(0, Math.min(19, input.length))) return null
  return date.toISOString()
}

export function draftRange(draft: EventDraft): EventRange | null {
  // During the autumn clock change two different UTC instants may have the same local input value.
  // Preserve exact chart timestamps unless that input has actually been edited.
  const startAt = draft.startExact ?? journalInputIso(draft.start)
  const endAt = draft.end ? (draft.endExact ?? journalInputIso(draft.end)) : null
  return startAt && (!draft.end || (endAt && Date.parse(endAt) > Date.parse(startAt))) ? { startAt, endAt } : null
}

/** A second raw measurement click sets the interval; order independent. A third starts a fresh draft. */
export function advanceDraft(current: EventDraft, selectedAt: string): EventDraft {
  const picked = journalLocalInput(selectedAt)
  if (!picked) return current
  const previous = current.startExact ?? journalInputIso(current.start)
  if (!previous || current.end) return { start: picked, end: '', startExact: selectedAt }
  if (Date.parse(selectedAt) === Date.parse(previous)) return current
  return Date.parse(selectedAt) < Date.parse(previous)
    ? { start: picked, end: current.start, startExact: selectedAt, endExact: current.startExact }
    : { start: current.start, end: picked, startExact: current.startExact, endExact: selectedAt }
}

/** ECharts richText tooltips interpret braces and pipes. Render literal text, never user-supplied markup. */
export function chartPlainText(text: string): string {
  return text.replace(/[{}|]/g, (char) => ({ '{': '｛', '}': '｝', '|': '｜' })[char]!).replace(/\s+/g, ' ').trim().slice(0, 180)
}
