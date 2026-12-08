/**
 * Timeline (docs/design.md §3 "Zeitleiste"): person view (colour per module) or family view (colour per person),
 * year headings with sticky month headings, module filter + year list in the left slot, year-wise range loading,
 * details · source · notes of the selected entry on the right.
 */
import { useEffect, useMemo, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatDateTime } from '@/core/format'
import { uiLocale } from '@/core/i18n'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Checkbox, EmptyState, LoadingLine, PersonBadge, personColorVar } from '@/core/ui'
import { useTimelineEvents, useTimelineOverview, yearStart, type TimelineEvent, type TimelineMode } from './api'
import { TimelineDetails, TimelineNotes, TimelineSource } from './TimelineContext'
import './timeline.css'

/** Stable colour per module: hash of the module name onto --chart-1..6 (or the event's own token). */
export function moduleColor(module: string, token?: string | null): string {
  if (token) return `var(--${token})`
  let hash = 0
  for (const char of module) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return `var(--chart-${(hash % 6) + 1})`
}

interface MonthGroup {
  key: string
  items: TimelineEvent[]
}
interface YearGroup {
  year: number
  months: MonthGroup[]
}

/** Events (newest first) -> years -> months, in local time. */
export function groupByYear(events: TimelineEvent[]): YearGroup[] {
  const years: YearGroup[] = []
  for (const event of events) {
    const date = new Date(event.at)
    const year = date.getFullYear()
    const key = `${year}-${String(date.getMonth() + 1).padStart(2, '0')}`
    let group = years[years.length - 1]
    if (!group || group.year !== year) {
      group = { year, months: [] }
      years.push(group)
    }
    let month = group.months[group.months.length - 1]
    if (!month || month.key !== key) {
      month = { key, items: [] }
      group.months.push(month)
    }
    month.items.push(event)
  }
  return years
}

const isoDate = (value: string | null | undefined) => (value ? value.slice(0, 10) : null)

export default function TimelinePage() {
  const { t } = useTranslation('timeline')
  const navigate = useNavigate()
  const { person, personId, persons } = useActivePerson()
  const [mode, setMode] = useState<TimelineMode>('person')
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [jumpYear, setJumpYear] = useState<number | null>(null)
  const scopeId = mode === 'person' ? personId : null

  const overview = useTimelineOverview(mode, scopeId)
  const first = overview.data?.first ?? null
  const timeline = useTimelineEvents(mode, scopeId, first)
  const { events, loadedFrom, hasNextPage, isFetchingNextPage, fetchNextPage, jumpTo } = timeline

  const moduleCounts = useMemo(() => {
    const fromOverview = overview.data?.modules ?? []
    if (fromOverview.length > 0) return fromOverview
    const map = new Map<string, number>()
    for (const event of events) map.set(event.module, (map.get(event.module) ?? 0) + 1)
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([module, count]) => ({ module, count }))
  }, [overview.data, events])
  const visible = useMemo(() => events.filter((e) => !hidden.has(e.module)), [events, hidden])
  const groups = useMemo(() => groupByYear(visible), [visible])
  const selected = events.find((e) => e.id === selectedId) ?? null
  const personById = (id: string) => persons.find((p) => p.id === id)
  const selectedPerson = selected ? personById(selected.personId) : undefined

  // Reset selection and a pending year jump when the scope changes
  useEffect(() => {
    setSelectedId(null)
    setJumpYear(null)
  }, [mode, personId])

  // Year jump: load back to that year (one request), then scroll to its heading
  useEffect(() => {
    if (jumpYear === null) return
    const loaded = loadedFrom ? new Date(loadedFrom) <= yearStart(jumpYear) : false
    if (!loaded && hasNextPage) {
      if (!isFetchingNextPage) {
        jumpTo(jumpYear)
        void fetchNextPage()
      }
      return
    }
    document.getElementById(`tl-year-${jumpYear}`)?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
    setJumpYear(null)
  }, [jumpYear, loadedFrom, hasNextPage, isFetchingNextPage, fetchNextPage, jumpTo])

  useTheaContext({
    module: 'timeline',
    screen: mode === 'family' ? 'family' : 'list',
    personId: scopeId,
    range: loadedFrom ? { from: isoDate(loadedFrom), to: new Date().toISOString().slice(0, 10) } : null,
    selection: selected?.ref ? { type: selected.ref.type, id: selected.ref.id, label: selected.title } : null,
    viewText: mode === 'family' ? `${t('nav.title')} › ${t('family')}` : t('nav.title'),
  })

  const monthLabel = (key: string) =>
    new Intl.DateTimeFormat(uiLocale(), { month: 'long', year: 'numeric' }).format(new Date(`${key}-15T12:00:00`))
  const toggle = (module: string) =>
    setHidden((set) => {
      const next = new Set(set)
      if (next.has(module)) next.delete(module)
      else next.add(module)
      return next
    })
  const open = (event: TimelineEvent) => {
    if (event.url) navigate(event.url)
  }
  const onEntryKey = (event: KeyboardEvent<HTMLButtonElement>, item: TimelineEvent) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    if (selectedId === item.id) open(item)
    else setSelectedId(item.id)
  }
  const color = (event: TimelineEvent, owner?: Person) =>
    mode === 'family' ? personColorVar(owner?.color) : moduleColor(event.module, event.color)

  const needsPerson = mode === 'person' && !personId
  const loading = !needsPerson && timeline.isPending
  const years = overview.data?.years ?? []

  return (
    <Page
      title={t('nav.title')}
      breadcrumb={mode === 'person' && person ? <span>{person.displayName}</span> : <span>{t('family')}</span>}
      actions={
        <div className="seg" role="group" aria-label={t('view')}>
          <button type="button" aria-pressed={mode === 'person'} onClick={() => setMode('person')}>
            {t('person')}
          </button>
          <button type="button" aria-pressed={mode === 'family'} onClick={() => setMode('family')}>
            {t('family')}
          </button>
        </div>
      }
    >
      {(moduleCounts.length > 0 || years.length > 0) && (
        <SidebarSlot>
          {moduleCounts.length > 0 && (
            <>
              <div className="nav-section">{t('filter')}</div>
              <div className="stack tl-modules">
                {moduleCounts.map(({ module, count }) => (
                  <Checkbox
                    key={module}
                    label={
                      <span className="tl-filter" style={{ '--tl-color': moduleColor(module) } as CSSProperties}>
                        {t(`modules.${module}`, { defaultValue: module })}
                        <span className="tl-count">{count}</span>
                      </span>
                    }
                    checked={!hidden.has(module)}
                    onChange={() => toggle(module)}
                  />
                ))}
              </div>
            </>
          )}
          {years.length > 0 && (
            <>
              <div className="nav-section">{t('years')}</div>
              <ul className="tl-years">
                {years.map(({ year, count }) => (
                  <li key={year}>
                    <button type="button" className="tl-year-btn" onClick={() => setJumpYear(year)}>
                      <span>{year}</span>
                      <span className="tl-count">{count}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </SidebarSlot>
      )}
      {mode === 'family' && persons.length > 1 && (
        <div className="row wrap tl-legend" aria-label={t('legend')}>
          {persons.map((p) => (
            <PersonBadge key={p.id} name={p.displayName} color={p.color} />
          ))}
        </div>
      )}
      {needsPerson && (
        <EmptyState icon="users" title={t('noPerson')} action={<Link className="btn primary" to="/persons">{t('managePersons')}</Link>} />
      )}
      {loading && <LoadingLine label={t('common:state.loading')} />}
      {timeline.error && <EmptyState error icon="alert" title={errorMessage(timeline.error, t)} />}
      {!loading && !needsPerson && timeline.data && visible.length === 0 && (
        <EmptyState
          icon="timeline"
          title={events.length > 0 ? t('allHidden') : hasNextPage ? t('emptyRecent') : t('empty')}
          text={events.length > 0 || hasNextPage ? undefined : t('emptyText')}
          action={
            events.length === 0 && !hasNextPage ? (
              <Link className="btn primary" to="/documents">
                {t('emptyAction')}
              </Link>
            ) : undefined
          }
        />
      )}
      {groups.length > 0 && (
        <ol className="timeline tl-timeline">
          {groups.map((group) => (
            <li key={group.year} className="tl-year">
              <h2 className="tl-year-head" id={`tl-year-${group.year}`}>
                {group.year}
              </h2>
              {group.months.map((month) => (
                <div key={month.key} className="tl-month">
                  <div className="timeline-month eyebrow">{monthLabel(month.key)}</div>
                  <ol className="timeline-list">
                    {month.items.map((event) => {
                      const owner = personById(event.personId)
                      return (
                        <li key={event.id} className="timeline-item" style={{ '--tl-color': color(event, owner) } as CSSProperties}>
                          <button
                            type="button"
                            className="tl-entry"
                            aria-pressed={selectedId === event.id}
                            onClick={() => setSelectedId(event.id)}
                            onDoubleClick={() => open(event)}
                            onKeyDown={(e) => onEntryKey(e, event)}
                          >
                            <span className="tl-entry-head">
                              <h3>{event.title}</h3>
                              {mode === 'family' && owner && <PersonBadge name={owner.displayName} color={owner.color} />}
                            </span>
                            {event.summary && <p>{event.summary}</p>}
                            <span className="tl-entry-foot">
                              <time dateTime={event.at}>{event.precision === 'date' ? formatDate(event.at) : formatDateTime(event.at)}</time>
                              <span className="tl-module">{t(`modules.${event.module}`, { defaultValue: event.module })}</span>
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ol>
                </div>
              ))}
            </li>
          ))}
        </ol>
      )}
      {!needsPerson && timeline.data && (
        <div className="tl-more">
          {hasNextPage ? (
            <Button icon="chevron-down" busy={isFetchingNextPage} onClick={() => void fetchNextPage()}>
              {t('loadOlder')}
            </Button>
          ) : (
            events.length > 0 && <span className="tiny muted">{t('allLoaded')}</span>
          )}
          {loadedFrom && hasNextPage && <span className="tiny muted">{t('loadedSince', { date: formatDate(loadedFrom) })}</span>}
        </div>
      )}
      {selected && (
        <ContextPanel
          openOnPhone
          tabs={[
            {
              id: 'details',
              content: <TimelineDetails event={selected} person={selectedPerson ?? null} onOpen={() => open(selected)} />,
            },
            { id: 'source', content: <TimelineSource event={selected} /> },
            { id: 'notes', content: <TimelineNotes event={selected} canWrite={selectedPerson?.canWrite ?? false} /> },
          ]}
        />
      )}
    </Page>
  )
}
