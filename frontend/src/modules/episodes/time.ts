/** Time helpers: datetime-local values, elapsed time ("vor 4 h 10 min"), a ticking clock. Facts only –
 *  nothing here computes a next dose or an interval. */
import type { TFunction } from 'i18next'
import { useEffect, useState } from 'react'

const pad = (n: number) => String(n).padStart(2, '0')

/** `YYYY-MM-DDTHH:mm` in local time for `<input type="datetime-local">`. */
export function toLocalInput(value: Date | string = new Date()): string {
  const date = typeof value === 'string' ? new Date(value) : value
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** Local datetime-input value -> ISO string with timezone (UTC). Empty -> now. */
export function fromLocalInput(value: string): string {
  const date = value ? new Date(value) : new Date()
  return (Number.isNaN(date.getTime()) ? new Date() : date).toISOString()
}

/** Long form, German dative ("2 Tagen 6 Stunden") – used for "läuft seit" and for elapsed times ≥ 1 day. */
export function formatDuration(ms: number, t: TFunction): string {
  const totalMinutes = Math.max(0, Math.floor(ms / 60_000))
  const days = Math.floor(totalMinutes / 1440)
  const hours = Math.floor((totalMinutes % 1440) / 60)
  const minutes = totalMinutes % 60
  if (days) return [t('episodes:ago.days', { count: days }), hours ? t('episodes:ago.hours', { count: hours }) : ''].filter(Boolean).join(' ')
  if (hours) return [t('episodes:ago.hours', { count: hours }), minutes ? t('episodes:ago.minutes', { count: minutes }) : ''].filter(Boolean).join(' ')
  return t('episodes:ago.minutes', { count: minutes })
}

/** Elapsed time since a past event: "4 h 10 min"; from one day on the long form. */
export function formatAgo(ms: number, t: TFunction): string {
  const totalMinutes = Math.max(0, Math.floor(ms / 60_000))
  if (totalMinutes >= 1440) return formatDuration(ms, t)
  const h = Math.floor(totalMinutes / 60)
  const m = totalMinutes % 60
  if (h && m) return t('episodes:ago.hm', { h, m })
  if (h) return t('episodes:ago.h', { h })
  if (m) return t('episodes:ago.m', { m })
  return t('episodes:ago.lessThanMinute')
}

/** Current time, re-rendered every `intervalMs` (default one minute). */
export function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs)
    return () => window.clearInterval(id)
  }, [intervalMs])
  return now
}
