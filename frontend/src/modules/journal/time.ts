/** Interpret date-only input as a local calendar day, never as midnight UTC. */
export function parseDateTime(value: string | null | undefined): Date | null {
  if (!value) return null
  const parsed = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00` : value)
  return Number.isFinite(parsed.getTime()) ? parsed : null
}

const pad = (n: number) => String(n).padStart(2, '0')

export function dateOf(value: string | Date): string {
  const date = typeof value === 'string' ? parseDateTime(value) : value
  if (!date) return ''
  return `${String(date.getFullYear()).padStart(4, '0')}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** Seconds and milliseconds remain intact for imported or chart-selected timestamps. */
export function toLocalInput(value?: string | Date | null): string {
  const date = typeof value === 'string' ? parseDateTime(value) : value ?? new Date()
  if (!date) return ''
  const seconds = date.getSeconds() || date.getMilliseconds() ? `:${pad(date.getSeconds())}` : ''
  const millis = date.getMilliseconds() ? `.${String(date.getMilliseconds()).padStart(3, '0')}` : ''
  return `${dateOf(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}${seconds}${millis}`
}

export function rangeBounds(from: string, to: string) {
  const start = parseDateTime(from)
  const end = parseDateTime(to)
  if (end) end.setDate(end.getDate() + 1)
  return { start: start?.toISOString(), end: end?.toISOString() }
}

/** Local calendar arithmetic; adding a day is not necessarily adding 24 hours (DST). */
export function shiftLocalDay(day: string, delta: number): string {
  const date = parseDateTime(day)
  if (!date) return ''
  date.setDate(date.getDate() + delta)
  return dateOf(date)
}

export function weekStart(day: string): string {
  const date = parseDateTime(day)
  if (!date) return ''
  return shiftLocalDay(day, -((date.getDay() + 6) % 7))
}

/** An interval ending at midnight does not count as touching the following day. */
export function eventTouchesDay(event: { startAt: string; endAt: string | null }, day: string): boolean {
  const bounds = rangeBounds(day, day)
  const start = Date.parse(event.startAt)
  const end = event.endAt ? Date.parse(event.endAt) : start
  if (!bounds.start || !bounds.end || !Number.isFinite(start) || !Number.isFinite(end) || end < start) return false
  const from = Date.parse(bounds.start)
  const to = Date.parse(bounds.end)
  return start === end ? start >= from && start < to : start < to && end > from
}
