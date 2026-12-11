/** Person-specific health journal, with contextual annotations in the right sidebar. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatDateTime, formatNumber, todayIso } from '@/core/format'
import { useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, DateInput, Dialog, EmptyState, Field, Icon, IconButton, Input, KeyValue, LoadingLine, PersonBadge, Select, type IconName } from '@/core/ui'
import { getEvent, invalidateJournal, journalKeys, KINDS, listEvents, removeEvent, sourceLabelKey, type JournalEvent, type JournalKind } from './api'
import { JournalContext } from './JournalContext'
import { JournalForm } from './JournalForm'
import { JournalImport } from './JournalImport'
import { JournalSources } from './JournalSources'
import { dateOf, eventTouchesDay, rangeBounds, shiftLocalDay, weekStart } from './time'
import './journal.css'

const PAGE_SIZE = 150
const ICONS: Record<JournalKind, IconName> = {
  sport: 'activity', sleep: 'calendar', stress: 'heart', coffee: 'info', meal: 'clipboard',
  medication: 'pill', illness: 'thermometer', observation: 'note', other: 'note',
}

function KindBadge({ kind }: { kind: JournalKind }) {
  const { t } = useTranslation('journal')
  return <span className="journal-kind" data-kind={kind}><Icon name={ICONS[kind] ?? 'note'} />{t(`kinds.${kind}`)}</span>
}

function Tags({ tags }: { tags: string[] }) {
  return tags.length > 0 ? <span className="journal-tags">{tags.map((tag) => <Badge key={tag} tone="neutral">{tag}</Badge>)}</span> : null
}

function Duration({ event }: { event: JournalEvent }) {
  const { t } = useTranslation('journal')
  if (!event.endAt) return <>{t('fields.point')}</>
  const mins = Math.round((Date.parse(event.endAt) - Date.parse(event.startAt)) / 60000)
  return <>{mins < 1 ? t('duration.short') : mins < 60 ? t('duration.minutes', { count: mins }) : t('duration.hours', { hours: formatNumber(mins / 60, 1) })}</>
}

function EventList({ events, selectedId, onSelect }: { events: JournalEvent[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const { t, i18n } = useTranslation('journal')
  const sorted = [...events].sort((a, b) => Date.parse(b.startAt) - Date.parse(a.startAt))
  const groups = new Map<string, JournalEvent[]>()
  for (const event of sorted) {
    const day = dateOf(event.startAt)
    groups.set(day, [...(groups.get(day) ?? []), event])
  }
  const time = (value: string) => new Intl.DateTimeFormat(i18n.language, { hour: '2-digit', minute: '2-digit' }).format(new Date(value))
  return <div className="journal-list stack">
    {[...groups.entries()].map(([day, items]) => <section key={day} className="journal-day">
      <h3 className="journal-day-heading"><Icon name="calendar" />{formatDate(day)} <span className="muted small">{t('list.count', { count: items.length })}</span></h3>
      <div className="journal-day-items">
        {items.map((event) => <button key={event.id} type="button" className="journal-event" aria-pressed={event.id === selectedId} data-thea-ref={`journal_event:${event.id}`} onClick={() => onSelect(event.id)}>
          <span className="journal-time num"><strong>{time(event.startAt)}</strong>{event.endAt && <span className="tiny muted">– {dateOf(event.endAt) === day ? time(event.endAt) : formatDateTime(event.endAt)}</span>}</span>
          <span className="journal-event-main"><span className="journal-event-title"><strong>{event.title}</strong><KindBadge kind={event.kind} /></span>
            {event.description && <span className="journal-excerpt small muted">{event.description}</span>}
            <Tags tags={event.tags ?? []} />
          </span>
          <span className="journal-event-meta"><span className="small muted"><Duration event={event} /></span>{event.source !== 'manual' && <span className="tiny muted"><Icon name="download" />{t(sourceLabelKey(event.source), { defaultValue: event.source })}</span>}
            {(event.documents?.length ?? 0) > 0 && <span className="tiny muted"><Icon name="document" />{event.documents.length}</span>}
          </span>
          <Icon name="chevron-right" className="journal-chevron" />
        </button>)}
      </div>
    </section>)}
  </div>
}

function WeekOverview({ anchor, events, from, to, onRange }: { anchor: string; events: JournalEvent[]; from: string; to: string; onRange: (from: string, to: string) => void }) {
  const { t, i18n } = useTranslation('journal')
  const start = weekStart(anchor)
  const end = shiftLocalDay(start, 6)
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = shiftLocalDay(start, index)
    const visible = (!from || date >= from) && (!to || date <= to)
    return { date, count: visible ? events.filter((event) => eventTouchesDay(event, date)).length : null }
  })
  const max = Math.max(1, ...days.map(({ count }) => count ?? 0))
  function moveWeek(delta: number) {
    const from = shiftLocalDay(start, delta * 7)
    onRange(from, shiftLocalDay(from, 6))
  }
  return <section className="journal-week stack" aria-label={t('week.title')}>
    <div className="row wrap journal-week-head"><h3>{t('week.title')}</h3>
      <IconButton icon="chevron-left" label={t('week.previous')} onClick={() => moveWeek(-1)} />
      <span className="small num">{formatDate(start)} – {formatDate(end)}</span>
      <IconButton icon="chevron-right" label={t('week.next')} onClick={() => moveWeek(1)} />
      <Button size="small" onClick={() => onRange(start, end)}>{t('week.show')}</Button>
    </div>
    <div className="journal-week-days">{days.map(({ date, count }) => <button key={date} type="button" className="journal-week-day" aria-pressed={from === date && to === date} aria-label={`${formatDate(date)}, ${count === null ? t('week.outside') : t('list.count', { count })}`} onClick={() => onRange(date, date)}>
      <span className="tiny muted">{new Intl.DateTimeFormat(i18n.language, { weekday: 'short' }).format(new Date(`${date}T12:00:00`))}</span>
      <strong className="num">{Number(date.slice(-2))}</strong>
      <span className="journal-day-bar" aria-hidden><span style={{ width: `${100 * (count ?? 0) / max}%` }} /></span>
      <span className="tiny num">{count ?? '–'}</span>
    </button>)}</div>
    <p className="tiny muted">{t('week.hint')}</p>
  </section>
}

function EventDetails({ event, canWrite, onEdit, onRemove }: { event: JournalEvent; canWrite: boolean; onEdit: () => void; onRemove: () => void }) {
  const { t } = useTranslation('journal')
  return <section className="stack journal-detail" data-thea-ref={`journal_event:${event.id}`} aria-label={event.title}>
    <h3>{event.title}</h3>
    <div className="row wrap"><KindBadge kind={event.kind} /><Badge tone="neutral">{t(sourceLabelKey(event.source), { defaultValue: event.source })}</Badge></div>
    <KeyValue items={[[t('fields.start'), formatDateTime(event.startAt)], [t('fields.end'), event.endAt ? formatDateTime(event.endAt) : t('fields.point')], [t('fields.duration'), <Duration event={event} />]]} />
    {event.description && <p className="journal-description">{event.description}</p>}
    <Tags tags={event.tags ?? []} />
    {canWrite && <div className="row wrap"><Button size="small" icon="pencil" onClick={onEdit}>{t('common:actions.edit')}</Button><Button size="small" icon="trash" variant="danger" onClick={onRemove}>{t('common:actions.delete')}</Button></div>}
    <Link className="btn" to={`/trends?date=${dateOf(event.startAt)}`}><Icon name="activity" />{t('actions.trends')}</Link>
    <JournalContext event={event} />
  </section>
}

function PersonJournal({ person }: { person: Person }) {
  const { t } = useTranslation('journal')
  const { openContext } = useLayout()
  const [params, setParams] = useSearchParams()
  const urlDate = params.get('date') ?? ''
  const dateFilter = params.get('new') !== '1' && /^\d{4}-\d{2}-\d{2}$/.test(urlDate) && dateOf(urlDate) === urlDate ? urlDate : ''
  const [from, setFrom] = useState(dateFilter)
  const [to, setTo] = useState(dateFilter)
  const [kind, setKind] = useState<JournalKind | ''>('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [tab, setTab] = useState('details')
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [importing, setImporting] = useState(false)
  useEffect(() => {
    if (dateFilter) { setFrom(dateFilter); setTo(dateFilter); setOffset(0) }
  }, [dateFilter])
  const client = useQueryClient()
  const selectedId = params.get('event')
  const creating = params.get('new') === '1' && person.canWrite
  const invalidRange = Boolean(from && to && from > to)
  const filters = { personId: person.id, ...rangeBounds(from, to), kind: kind || undefined, limit: PAGE_SIZE, offset }
  const query = useQuery({ queryKey: journalKeys.events(filters), queryFn: () => listEvents(filters), enabled: !invalidRange })
  const rows = (query.data?.items ?? []).filter((item) => item.personId === person.id)
  const needle = search.trim().toLocaleLowerCase()
  const visibleRows = needle ? rows.filter((event) => [event.title, event.description, t(`kinds.${event.kind}`), ...(event.tags ?? [])].some((value) => value?.toLocaleLowerCase().includes(needle))) : rows
  const inList = rows.find((event) => event.id === selectedId)
  const detail = useQuery({ queryKey: journalKeys.event(person.id, selectedId ?? ''), queryFn: () => getEvent(selectedId!), enabled: Boolean(selectedId && !inList) })
  const selected = inList ?? (detail.data?.personId === person.id ? detail.data : null)
  const [activeSelectedId, setActiveSelectedId] = useState(selectedId)
  if (activeSelectedId !== selectedId) {
    setActiveSelectedId(selectedId)
    setTab('details')
    setEditing(false)
    setConfirm(false)
  }

  useTheaContext({ module: 'journal', screen: selected ? 'detail' : 'list', personId: person.id,
    entities: rows.slice(0, 40).map((event) => ({ type: 'journal_event', id: event.id, label: event.title })),
    selection: selected ? { type: 'journal_event', id: selected.id, label: selected.title } : null,
    range: !invalidRange && (from || to) ? { from: from || null, to: to || null } : selected ? { from: dateOf(selected.startAt), to: dateOf(selected.endAt ?? selected.startAt) } : null,
    viewText: t('nav.title') })

  function chooseEvent(id: string) { setParams({ event: id }); setTab('details'); openContext() }
  function chooseNew() { setParams({ new: '1' }) }
  function closeForm() {
    setEditing(false)
    if (creating) setParams({})
  }
  function afterSave(event: JournalEvent) {
    setEditing(false)
    if (creating) { setFrom(''); setTo(''); setKind(''); setSearch(''); setOffset(0) }
    chooseEvent(event.id)
  }
  const deletion = useMutation({
    mutationFn: (id: string) => removeEvent(id),
    onSuccess: async () => { setConfirm(false); setParams({}); setOffset(0); await invalidateJournal(client) },
  })
  const total = query.data?.total ?? 0
  const today = todayIso()
  function setPeriod(first: string, last: string) { setFrom(first); setTo(last); setOffset(0) }
  const presets = [{ key: 'today', from: today, to: today }, { key: 'week', from: shiftLocalDay(today, -6), to: today }, { key: 'month', from: shiftLocalDay(today, -29), to: today }, { key: 'allDates', from: '', to: '' }]
  const noSelection = selectedId ? detail.isPending ? <LoadingLine label={t('common:state.loading')} /> : <p className="small muted">{t('list.notFound')}</p> : <div className="stack"><p className="muted small">{t('list.selectHint')}</p>{person.canWrite && <Button icon="plus" onClick={chooseNew}>{t('actions.new')}</Button>}</div>

  return <Page title={t('nav.title')} actions={<><PersonBadge name={person.displayName} color={person.color} />{person.canWrite && <><Button icon="upload" onClick={() => setImporting(true)}>{t('import.title')}</Button><Button variant="primary" icon="plus" onClick={chooseNew}>{t('actions.new')}</Button></>}</>}>
    <div className="stack journal-page">
      <p className="muted small">{t('intro')}</p>
      <div className="seg journal-presets" role="group" aria-label={t('filters.quick')}>{presets.map((preset) => <button key={preset.key} type="button" aria-pressed={from === preset.from && to === preset.to} onClick={() => setPeriod(preset.from, preset.to)}>{t(`filters.${preset.key}`)}</button>)}</div>
      <div className="journal-filters">
        <Field label={t('filters.from')}><DateInput value={from} max={to || undefined} onValueChange={(value) => { setFrom(value ?? ''); setOffset(0) }} /></Field>
        <Field label={t('filters.to')}><DateInput value={to} min={from || undefined} onValueChange={(value) => { setTo(value ?? ''); setOffset(0) }} /></Field>
        <Field label={t('filters.kind')}><Select value={kind} onChange={(e) => { setKind(e.target.value as JournalKind | ''); setOffset(0) }} options={[{ value: '', label: t('filters.all') }, ...KINDS.map((value) => ({ value, label: t(`kinds.${value}`) }))]} /></Field>
        <Field label={t('filters.search')} className="journal-search"><Input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder={t('filters.searchPlaceholder')} /></Field>
        <Button size="small" variant="ghost" icon="x" disabled={!kind && !from && !to && !search} onClick={() => { setKind(''); setSearch(''); setPeriod('', '') }}>{t('filters.reset')}</Button>
      </div>
      {!invalidRange && !query.isError && !query.isPending && <WeekOverview anchor={to || (rows.length ? dateOf(rows[0].startAt) : from || today)} events={visibleRows} from={from} to={to} onRange={setPeriod} />}
      {invalidRange ? <p role="alert" className="field-error">{t('errors.dateOrder')}</p> : query.isPending ? <LoadingLine label={t('common:state.loading')} /> : query.isError ? <EmptyState error icon="alert" title={errorMessage(query.error, t)} action={<Button onClick={() => void query.refetch()}>{t('common:actions.retry')}</Button>} /> : rows.length === 0 ? <EmptyState icon="calendar" title={t('list.empty')} text={t('list.emptyHint')} action={person.canWrite ? <Button icon="plus" onClick={chooseNew}>{t('actions.new')}</Button> : undefined} /> : <>
        <div className="journal-list-head row"><span className="small muted">{t('list.total', { count: total })}{needle && ` · ${t('list.matches', { count: visibleRows.length })}`}</span><Link className="small" to="/trends">{t('actions.allTrends')}</Link></div>
        {visibleRows.length ? <EventList events={visibleRows} selectedId={selectedId} onSelect={chooseEvent} /> : <EmptyState compact icon="search" title={t('list.noMatches')} action={<Button onClick={() => setSearch('')}>{t('filters.clearSearch')}</Button>} />}
      </>}
      {!invalidRange && total > PAGE_SIZE && <div className="row wrap journal-pagination">
        <Button size="small" icon="chevron-left" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>{t('list.previous')}</Button>
        <span className="small muted">{t('list.page', { start: offset + 1, end: offset + rows.length, total })}</span>
        <Button size="small" icon="chevron-right" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>{t('list.next')}</Button>
      </div>}
    </div>
    <ContextPanel active={tab} onActiveChange={setTab} selectionKey={selected?.id ?? null} initiallyOpen={false} tabs={[
      { id: 'details', content: selected ? <EventDetails event={selected} canWrite={person.canWrite} onEdit={() => setEditing(true)} onRemove={() => setConfirm(true)} /> : noSelection },
      { id: 'source', content: selected ? <JournalSources key={selected.id} event={selected} canWrite={person.canWrite} /> : noSelection },
      { id: 'notes', content: selected ? <NotesPanel key={selected.id} targetType="journal_event" targetId={selected.id} canWrite={person.canWrite} /> : noSelection },
    ]} />
    {(creating || (editing && selected && person.canWrite)) && <JournalForm key={creating ? `new:${params.get('start')}:${params.get('end')}:${params.get('date')}` : selected!.id} personId={person.id} event={creating ? undefined : selected ?? undefined} prefillStart={creating ? params.get('start') : null} prefillEnd={creating ? params.get('end') : null} prefillDate={creating ? params.get('date') : null} onSaved={afterSave} onClose={closeForm} />}
    {importing && person.canWrite && <JournalImport personId={person.id} onClose={() => setImporting(false)} onImported={() => { setFrom(''); setTo(''); setKind(''); setSearch(''); setOffset(0) }} />}
    {selected && person.canWrite && confirm && <Dialog open title={t('delete.title')} onClose={() => { if (!deletion.isPending) setConfirm(false) }} footer={<><Button variant="ghost" disabled={deletion.isPending} onClick={() => setConfirm(false)}>{t('common:actions.cancel')}</Button><Button variant="danger-primary" busy={deletion.isPending} onClick={() => deletion.mutate(selected.id)}>{t('common:actions.delete')}</Button></>}>
      <p>{t('delete.text', { title: selected.title })}</p>{deletion.error && <p role="alert" className="field-error">{errorMessage(deletion.error, t)}</p>}
    </Dialog>}
  </Page>
}

export default function JournalPage() {
  const { t } = useTranslation('journal')
  const { person } = useActivePerson()
  const previous = useRef<string | null>(null)
  const [params, setParams] = useSearchParams()
  const switched = Boolean(person && previous.current && previous.current !== person.id)
  useEffect(() => {
    if (person && previous.current && previous.current !== person.id) {
      const clean = new URLSearchParams(params)
      for (const key of ['new', 'start', 'end', 'date', 'event']) clean.delete(key)
      setParams(clean, { replace: true })
    }
    previous.current = person?.id ?? null
  }, [person?.id, params, setParams])
  if (!person) return <NoPersonJournal />
  if (switched) return <LoadingLine label={t('common:state.loading')} />
  return <PersonJournal key={person.id} person={person} />
}

function NoPersonJournal() {
  const { t } = useTranslation('journal')
  useTheaContext({ module: 'journal', screen: 'list', personId: null, viewText: t('nav.title') })
  return <EmptyState icon="users" title={t('noPerson')} />
}
