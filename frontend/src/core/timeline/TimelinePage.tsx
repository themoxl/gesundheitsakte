/**
 * Timeline (docs/design.md §3 "Zeitleiste"): person view (colour per module) or family view (colour per person),
 * calendar axis in the main area, module filter + year list in the left slot, year-wise range loading,
 * details · source · notes of the selected entry on the right.
 */
import { useEffect, useMemo, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { BODY_SIDES, isBodySide, useBodyOverview } from '@/core/body/api'
import { bodyAreaLabel, bodyTimelineLink, UNASSIGNED_BODY_AREA, type TimelineBodyFilter } from '@/core/body/links'
import { formatDate } from '@/core/format'
import { uiLocale } from '@/core/i18n'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Checkbox, EmptyState, Field, LoadingLine, PersonBadge, personColorVar, Select } from '@/core/ui'
import { useTimelineEvents, useTimelineOverview, yearStart, type TimelineEvent, type TimelineMode } from './api'
import { TimelineAxis, groupByMonth } from './TimelineAxis'
import { TimelineDetails, TimelineNotes, TimelineSource } from './TimelineContext'
import './timeline.css'

/** Stable colour per module: hash of the module name onto --chart-1..6 (or the event's own token). */
export function moduleColor(module: string, token?: string | null): string {
  if (token) return `var(--${token})`
  let hash = 0
  for (const char of module) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return `var(--chart-${(hash % 6) + 1})`
}

const isoDate = (value: string | null | undefined) => (value ? value.slice(0, 10) : null)

export default function TimelinePage() {
  const { t } = useTranslation('timeline')
  const navigate = useNavigate()
  const [query] = useSearchParams()
  const { person, personId, persons } = useActivePerson()
  const [mode, setMode] = useState<TimelineMode>('person')
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [pickedDate, setPickedDate] = useState<{ month: string; day?: number } | null>(null)
  const [jumpYear, setJumpYear] = useState<number | null>(null)
  const scopeId = mode === 'person' ? personId : null
  const bodyArea = query.get('bodyArea') || undefined
  const bodySystem = query.get('bodySystem') || undefined
  const rawSide = query.get('bodySide')
  const bodySide = isBodySide(rawSide) ? rawSide : undefined
  const bodyFilter: TimelineBodyFilter = { area: bodyArea, system: bodySystem, side: bodySide }
  const bodyFiltered = Boolean(bodyArea || bodySystem || bodySide)
  const body = useBodyOverview(personId, bodyFiltered)
  const area = body.data?.regions.flatMap((region) => region.areas).find((item) => item.id === bodyArea)
  const system = body.data?.systems.find((item) => item.id === bodySystem)
  const areaLabel = bodyArea === UNASSIGNED_BODY_AREA
    ? t('body:overview.unassigned')
    : bodyArea && bodyAreaLabel(body.data, bodyArea, (list, count) => t('body:filter.areasMore', { list, count }))
  const systemLabel = system?.label ?? bodySystem

  const overview = useTimelineOverview(mode, scopeId, bodyFilter)
  const timeline = useTimelineEvents(mode, scopeId, bodyFilter, overview.data, overview.isPending)
  const { events, loadedFrom, hasNextPage, isFetchingNextPage, fetchNextPage, jumpTo } = timeline

  const moduleCounts = useMemo(() => {
    const fromOverview = overview.data?.modules ?? []
    if (fromOverview.length > 0) return fromOverview
    const map = new Map<string, number>()
    for (const event of events) map.set(event.module, (map.get(event.module) ?? 0) + 1)
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([module, count]) => ({ module, count }))
  }, [overview.data, events])
  const visible = useMemo(() => events.filter((e) => !hidden.has(e.module)), [events, hidden])
  const months = useMemo(() => groupByMonth(visible), [visible])
  const monthKeys = [...months.keys()]
  const month = pickedDate?.month ?? monthKeys[0]
  const days = months.get(month)
  const pickedDay = pickedDate?.day
  const day = pickedDay !== undefined && days?.has(pickedDay) ? pickedDay : days?.keys().next().value
  const entries = day === undefined ? [] : days?.get(day) ?? []
  const olderMonth = monthKeys.find((key) => key < month)
  const newerMonth = monthKeys.findLast((key) => key > month)
  const selected = entries.find((e) => e.id === selectedId) ?? null
  const personById = (id: string) => persons.find((p) => p.id === id)
  const selectedPerson = selected ? personById(selected.personId) : undefined

  // Reset selection and a pending year jump when the scope changes
  useEffect(() => {
    setSelectedId(null)
    setPickedDate(null)
    setJumpYear(null)
  }, [mode, personId, bodyArea, bodySystem, bodySide])

  // Year jump: load back to that year in one request and show its latest visible month.
  useEffect(() => {
    if (jumpYear === null || isFetchingNextPage) return
    const loaded = loadedFrom ? new Date(loadedFrom) <= yearStart(jumpYear) : false
    if (!loaded && hasNextPage) return
    const target = [...months.keys()].find((key) => key.startsWith(`${jumpYear}-`))
    setPickedDate({ month: target ?? `${jumpYear}-01` })
    setSelectedId(null)
    setJumpYear(null)
    document.getElementById('tl-axis')?.scrollIntoView?.({ block: 'nearest' })
  }, [jumpYear, loadedFrom, hasNextPage, isFetchingNextPage, months])

  useTheaContext({
    module: 'timeline',
    screen: mode === 'family' ? 'family' : 'list',
    personId: scopeId,
    range: loadedFrom ? { from: isoDate(loadedFrom), to: new Date().toISOString().slice(0, 10) } : null,
    selection: selected?.ref ? { type: selected.ref.type, id: selected.ref.id, label: selected.title } : null,
    viewText: mode === 'family' ? `${t('nav.title')} › ${t('family')}` : t('nav.title'),
  })

  const selectDate = (month: string, day?: number) => {
    setPickedDate({ month, day })
    setSelectedId(null)
  }
  const selectYear = (year: number) => {
    setJumpYear(year)
    if (hasNextPage && loadedFrom && new Date(loadedFrom) > yearStart(year)) {
      jumpTo(year)
      void fetchNextPage().then((result) => {
        if (result.isFetchNextPageError) setJumpYear((current) => current === year ? null : current)
      })
    }
  }
  const toggle = (module: string) => {
    if (selected?.module === module) setSelectedId(null)
    setHidden((set) => {
      const next = new Set(set)
      if (next.has(module)) next.delete(module)
      else next.add(module)
      return next
    })
  }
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
  const timeFormatter = new Intl.DateTimeFormat(uiLocale(), { hour: '2-digit', minute: '2-digit' })

  const needsPerson = mode === 'person' && !personId
  const loading = !needsPerson && timeline.isPending
  const years = overview.data?.years ?? []
  const emptyTitle = events.length > 0 ? t('allHidden') : hasNextPage ? t('emptyRecent') : bodyFiltered ? t('body:filter.empty') : t('empty')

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
      {bodyFiltered && (
        <div className="row wrap tl-body-filter" role="group" aria-label={t('body:view.label')}>
          <Link className="btn small" to={bodySystem && !bodyArea ? '/body?view=systems' : '/body'}>{t('body:filter.back')}</Link>
          {areaLabel && <Badge tone="neutral">{t('body:filter.area', { label: areaLabel })}</Badge>}
          {systemLabel && <Badge tone="neutral">{t('body:filter.system', { label: systemLabel })}</Badge>}
          {area?.sided ? (
            <Field label={t('body:assignment.side')} className="tl-body-side">
              <Select
                value={bodySide ?? ''}
                placeholder={t('body:filter.sideAny')}
                options={BODY_SIDES.map((side) => ({ value: side, label: t(`body:sides.${side}`) }))}
                onChange={(event) => navigate(bodyTimelineLink({
                  ...bodyFilter,
                  side: isBodySide(event.target.value) ? event.target.value : undefined,
                }))}
              />
            </Field>
          ) : bodySide && <Badge tone="neutral">{t('body:filter.side', { label: t(`body:sides.${bodySide}`) })}</Badge>}
          <Link className="text-btn" to="/timeline">{t('body:filter.clear')}</Link>
        </div>
      )}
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
                    <button type="button" className="tl-year-btn" aria-current={month?.startsWith(`${year}-`) ? 'date' : undefined}
                      disabled={loading || isFetchingNextPage} onClick={() => selectYear(year)}>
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
          title={emptyTitle}
          text={events.length > 0 || hasNextPage || bodyFiltered ? undefined : t('emptyText')}
          action={
            events.length === 0 && !hasNextPage && !bodyFiltered ? (
              <Link className="btn primary" to="/documents">
                {t('emptyAction')}
              </Link>
            ) : undefined
          }
        />
      )}
      {visible.length > 0 && (
        <>
          <TimelineAxis month={month} days={days} selectedDay={day} olderMonth={olderMonth} newerMonth={newerMonth}
            onMonth={selectDate} onDay={(day) => selectDate(month, day)} color={(event) => color(event, personById(event.personId))} />
          {day !== undefined ? (
            <section className="tl-day-entries" aria-labelledby="tl-selected-date">
              <div className="tl-day-heading" aria-live="polite">
                <h2 id="tl-selected-date">{formatDate(`${month}-${String(day).padStart(2, '0')}`)}</h2>
                <span className="muted">{t('axis.entries', { count: entries.length })}</span>
              </div>
              <ul className="tl-cards">
                {entries.map((event) => {
                  const owner = personById(event.personId)
                  return (
                    <li key={event.id} className="tl-card" style={{ '--tl-color': color(event, owner) } as CSSProperties}>
                      <button type="button" className="tl-card-button" aria-pressed={selected?.id === event.id}
                        onClick={() => setSelectedId(event.id)} onDoubleClick={() => open(event)} onKeyDown={(e) => onEntryKey(e, event)}>
                        <span className="tl-card-meta">
                          <span className="tl-card-module">{t(`modules.${event.module}`, { defaultValue: event.module })}</span>
                          {event.precision === 'datetime' && <time dateTime={event.at}>{timeFormatter.format(new Date(event.at))}</time>}
                        </span>
                        <span className="tl-card-title">{event.title}</span>
                        {event.summary && <span className="tl-card-summary">{event.summary}</span>}
                        {mode === 'family' && owner && <PersonBadge name={owner.displayName} color={owner.color} />}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </section>
          ) : <p className="tl-day-entries muted" role="status">{t('axis.emptyMonth')}</p>}
        </>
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
          selectionKey={selected.id}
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
