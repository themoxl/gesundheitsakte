import { useLayoutEffect, useRef, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { uiLocale } from '@/core/i18n'
import { IconButton } from '@/core/ui'
import type { TimelineEvent } from './api'

/** Index newest-first events by their local calendar month and day. */
export function groupByMonth(events: TimelineEvent[]) {
  const months = new Map<string, Map<number, TimelineEvent[]>>()
  for (const event of events) {
    const date = new Date(event.at.length === 10 ? `${event.at}T12:00:00` : event.at)
    const month = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
    const day = date.getDate()
    let days = months.get(month)
    if (!days) {
      days = new Map()
      months.set(month, days)
    }
    const entries = days.get(day)
    if (entries) entries.push(event)
    else days.set(day, [event])
  }
  return months
}

interface TimelineAxisProps {
  month: string
  days: Map<number, TimelineEvent[]> | undefined
  selectedDay: number | undefined
  olderMonth: string | undefined
  newerMonth: string | undefined
  onMonth: (month: string) => void
  onDay: (day: number) => void
  color: (event: TimelineEvent) => string
}

export function TimelineAxis({ month, days, selectedDay, olderMonth, newerMonth, onMonth, onDay, color }: TimelineAxisProps) {
  const { t } = useTranslation('timeline')
  const scroll = useRef<HTMLDivElement>(null)
  const firstDay = new Date(`${month}-01T12:00:00`)
  const dayCount = new Date(firstDay.getFullYear(), firstDay.getMonth() + 1, 0).getDate()
  const monthFormat = new Intl.DateTimeFormat(uiLocale(), { month: 'long', year: 'numeric' })
  const dateFormat = new Intl.DateTimeFormat(uiLocale(), { dateStyle: 'full' })
  const monthLabel = (key: string) => monthFormat.format(new Date(`${key}-01T12:00:00`))

  useLayoutEffect(() => {
    const viewport = scroll.current
    if (!viewport) return
    const point = viewport.querySelector('[aria-pressed="true"]')
    if (!point) {
      viewport.scrollLeft = 0
      return
    }
    const bounds = viewport.getBoundingClientRect()
    const marker = point.getBoundingClientRect()
    if (marker.left < bounds.left || marker.right > bounds.right) {
      viewport.scrollLeft += marker.left - bounds.left - (bounds.width - marker.width) / 2
    }
  }, [month, selectedDay])

  return (
    <section className="tl-axis" id="tl-axis" aria-labelledby="tl-axis-month">
      <header className="tl-axis-head">
        <h2 id="tl-axis-month" aria-live="polite">{monthLabel(month)}</h2>
        <div className="tl-axis-nav">
          <IconButton icon="chevron-left" label={t('axis.older')} title={olderMonth ? monthLabel(olderMonth) : undefined}
            disabled={!olderMonth} onClick={() => olderMonth && onMonth(olderMonth)} />
          <IconButton icon="chevron-right" label={t('axis.newer')} title={newerMonth ? monthLabel(newerMonth) : undefined}
            disabled={!newerMonth} onClick={() => newerMonth && onMonth(newerMonth)} />
        </div>
      </header>
      <div className="tl-axis-scroll" ref={scroll}>
        <div className="tl-axis-scale" style={{ '--tl-days': dayCount } as CSSProperties}>
          {Array.from({ length: dayCount }, (_, index) => {
            const day = index + 1
            const events = days?.get(day)
            if (!events) {
              return <div key={day} className="tl-axis-tick" aria-hidden="true"><span>{day}</span></div>
            }
            const date = new Date(firstDay.getFullYear(), firstDay.getMonth(), day, 12)
            const label = `${dateFormat.format(date)} · ${t('axis.entries', { count: events.length })}`
            const single = events.length === 1 ? events[0] : null
            return (
              <button key={day} type="button" className="tl-axis-point" aria-pressed={day === selectedDay} aria-label={label}
                title={single ? `${label} · ${single.title}` : label} onClick={() => onDay(day)}
                style={single ? { '--tl-color': color(single) } as CSSProperties : undefined}>
                <span aria-hidden="true">{day}</span>
                <span className="tl-axis-dot" aria-hidden="true">{single ? null : events.length}</span>
              </button>
            )
          })}
        </div>
      </div>
    </section>
  )
}
