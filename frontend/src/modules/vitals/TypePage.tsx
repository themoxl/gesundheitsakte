/**
 * Per-type page (docs/design.md §3 "Verlauf"): chart with range and aggregation (day/week/month), value
 * table below, right sidebar Details · Quelle · Notizen. Clicking a chart point selects the table row.
 * Single types can be compared with other persons (person colours).
 */
import type { TFunction } from 'i18next'
import { useQueries, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { formatDate, formatDateTime, formatNumber, todayIso } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Checkbox, EmptyState, LoadingLine, Panel, PersonBadge, Table, type Column } from '@/core/ui'
import {
  getMeasurement,
  getOverview,
  getSeries,
  isVitalSlug,
  listMeasurements,
  vitalsError,
  vitalsKeys,
  type Bucket,
  type Measurement,
  type VitalSlug,
} from './api'
import { formatValue, measurementValue, measurementText, rangeStart, sourceLabel, TYPE_UNIT } from './format'
import { MeasurementDetails, MeasurementSource } from './MeasurementPanels'
import { MetricGuide } from './MetricGuide'
import { SHEETS } from './QuickSheets'
import { VitalsChart } from './VitalsChart'
import { isVitalRange, VitalRangeSummary, VITAL_RANGES, type VitalRange } from './VitalAnalytics'
import { JournalControls, JournalEventList } from './JournalLayer'
import { advanceDraft, draftRange, eventContainsAt, journalEventUrl, journalLocalInput, journalWindow, listJournalEvents, MAX_OVERLAY_EVENTS, visibleJournalEvents, type EventDraft } from './journal'
import './vitals.css'

const PAGE_SIZE = 50
const RANGES: VitalRange[] = [...VITAL_RANGES.map((days) => String(days) as VitalRange), 'all']
const BUCKETS: Bucket[] = ['raw', 'day', 'week', 'month']
const defaultBucket = (slug: VitalSlug): Bucket => ['pulse', 'resting_pulse', 'spo2', 'respiratory_rate'].includes(slug) ? 'day' : 'raw'
const PRIMARY_CODE: Record<VitalSlug, string> = {
  bp: 'bp_systolic',
  pulse: 'heart_rate',
  resting_pulse: 'heart_rate_resting',
  temperature: 'body_temperature',
  weight: 'body_weight',
  spo2: 'oxygen_saturation',
  respiratory_rate: 'respiratory_rate',
  height: 'body_height',
  bmi: 'bmi',
}

function columnsFor(slug: VitalSlug, t: TFunction): Column<Measurement>[] {
  const at: Column<Measurement> = { key: 'at', header: t('fields.at'), render: (m) => formatDateTime(m.at) }
  const source: Column<Measurement> = { key: 'source', header: t('fields.source'), render: (m) => <span className="small muted">{sourceLabel(m.source, t)}{!m.verified && <span className="vit-unverified">{t('details.unverified')}</span>}</span> }
  const note: Column<Measurement> = { key: 'note', header: t('fields.note'), render: (m) => <span className="small vit-note-cell">{m.note ?? ''}</span> }
  if (slug === 'bp') {
    return [
      at,
      { key: 'systolic', header: `${t('components.sysShort')} (mmHg)`, numeric: true, render: (m) => formatValue(m.values.systolic, 'bp') },
      { key: 'diastolic', header: `${t('components.diaShort')} (mmHg)`, numeric: true, render: (m) => formatValue(m.values.diastolic, 'bp') },
      { key: 'pulse', header: `${t('components.pulse')} (/min)`, numeric: true, render: (m) => formatValue(m.values.pulse, 'pulse') },
      source,
      note,
    ]
  }
  return [at, { key: 'value', header: `${t(`types.${slug}`)} (${TYPE_UNIT[slug]})`, numeric: true, render: (m) => formatValue(m.values.value, slug) }, source, note]
}

export default function TypePage() {
  const { t } = useTranslation('vitals')
  const { type } = useParams()
  const slug: VitalSlug = isVitalSlug(type) ? type : 'bp'
  const { person, persons } = useActivePerson()
  const personId = person?.id ?? null
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const { openContext } = useLayout()
  const [contextTab, setContextTab] = useState('details')
  const [bucket, setBucket] = useState<Bucket>(() => defaultBucket(slug))
  const [pages, setPages] = useState(1)
  const [tableScope, setTableScope] = useState<'period' | 'all'>('period')
  const [compare, setCompare] = useState<string[]>([])
  const [sheetOpen, setSheetOpen] = useState(false)
  const [showEvents, setShowEvents] = useState(true)
  const [marking, setMarking] = useState(false)
  const [draft, setDraft] = useState<EventDraft>({ start: '', end: '' })
  const selectedId = params.get('m')
  const rangeValue = params.get('range')
  const range = isVitalRange(rangeValue) ? rangeValue : '90'
  const days = range === 'all' ? null : Number(range)
  const today = todayIso()
  const dateValue = params.get('date')
  const to = dateValue && /^\d{4}-\d{2}-\d{2}$/.test(dateValue) && dateValue <= today && Number.isFinite(Date.parse(dateValue)) && rangeStart(1, new Date(`${dateValue}T12:00:00`)) === dateValue ? dateValue : today
  const from = rangeStart(days, new Date(`${to}T12:00:00`))
  const tableFrom = tableScope === 'period' ? from : null
  const tableTo = tableScope === 'period' ? to : null
  const setRange = (value: VitalRange) => {
    const next = new URLSearchParams(params)
    next.set('range', value)
    next.delete('m')
    setParams(next, { replace: true })
  }
  const setEnd = (value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set('date', value)
    else next.delete('date')
    next.delete('m')
    setParams(next, { replace: true })
  }

  useEffect(() => {
    setPages(1)
    setCompare([])
    setContextTab('details')
  }, [slug, personId])
  useEffect(() => setPages(1), [tableFrom, tableTo])
  useEffect(() => setBucket(defaultBucket(slug)), [slug])
  useEffect(() => {
    setMarking(false)
    setDraft({ start: '', end: '' })
  }, [personId, slug, from, to])

  const series = useQuery({
    queryKey: vitalsKeys.series(personId ?? '', slug, bucket, from, to),
    queryFn: () => getSeries(personId!, slug, bucket, from, to),
    enabled: personId !== null,
  })
  const overview = useQuery({
    queryKey: vitalsKeys.overview(personId ?? ''), queryFn: () => getOverview(personId!), enabled: personId !== null,
  })
  const overviewItem = Array.isArray(overview.data) ? overview.data.find((item) => item.type === slug) : undefined
  // Daily totals provide the full verified period incl. individual min/max and actual measurement counts,
  // even when a wearable's raw series is truncated or the chart uses weekly/monthly aggregation.
  const summarySeries = useQuery({
    queryKey: vitalsKeys.series(personId ?? '', slug, 'day', from, to),
    queryFn: () => getSeries(personId!, slug, 'day', from, to),
    enabled: personId !== null,
  })
  const others = persons.filter((p) => p.id !== personId)
  const compareSeries = useQueries({
    queries: compare
      .filter((id) => others.some((p) => p.id === id))
      .map((id) => ({ queryKey: vitalsKeys.series(id, slug, bucket, from, to), queryFn: () => getSeries(id, slug, bucket, from, to) })),
  })
  const eventWindow = useMemo(() => journalWindow(from, to), [from, to])
  const journal = useQuery({
    queryKey: ['journal', 'events', 'vitals', personId, eventWindow.start ?? null, eventWindow.end ?? null],
    queryFn: () => listJournalEvents(personId!, eventWindow),
    enabled: personId !== null,
  })
  const events = useMemo(() => personId && journal.data?.items
    ? visibleJournalEvents(journal.data.items, personId, eventWindow) : [], [journal.data, eventWindow, personId])
  const table = useQuery({
    queryKey: vitalsKeys.measurements(personId ?? '', slug, pages, tableFrom, tableTo),
    queryFn: () => listMeasurements(personId!, slug, PAGE_SIZE, PAGE_SIZE * (pages - 1), tableFrom, tableTo),
    enabled: personId !== null,
  })
  const rows = useMemo(() => table.data?.items ?? [], [table.data])
  const inTable = rows.find((m) => m.id === selectedId) ?? null
  const fetched = useQuery({
    queryKey: vitalsKeys.measurement(selectedId ?? ''),
    queryFn: () => getMeasurement(selectedId!),
    enabled: Boolean(selectedId) && !inTable && !table.isPending,
  })
  const selected = inTable ?? (fetched.data && fetched.data.personId === personId && fetched.data.type === slug ? fetched.data : null)
  const select = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('m', id)
    else next.delete('m')
    setParams(next, { replace: true })
    if (id) {
      setContextTab('details')
      openContext()
    }
  }

  // A selected older measurement (or a truncated event list) still needs its own
  // actual instant for the detail pane and Thea, independently of chart/table filters.
  const selectedAt = selected ? Date.parse(selected.at) : NaN
  const selectedNeedsLookup = Boolean(personId && Number.isFinite(selectedAt) && !journal.isPending && (
    journal.isError || (eventWindow.start && selectedAt < Date.parse(eventWindow.start)) ||
    (eventWindow.end && selectedAt >= Date.parse(eventWindow.end)) ||
    (journal.data && journal.data.total > journal.data.items.length)
  ))
  const selectedWindow = Number.isFinite(selectedAt) ? { start: new Date(selectedAt).toISOString(), end: new Date(selectedAt + 1).toISOString() } : {}
  const pointEvents = useQuery({
    queryKey: ['journal', 'events', 'vital-point', personId, selectedWindow.start ?? null],
    queryFn: () => listJournalEvents(personId!, selectedWindow),
    enabled: selectedNeedsLookup,
  })
  const typeName = t(`types.${slug}`)
  const relevantEvents = selectedNeedsLookup && pointEvents.data && personId ? visibleJournalEvents(pointEvents.data.items, personId, selectedWindow) : events
  const selectedEvents = selected ? relevantEvents.filter((event) => eventContainsAt(event, selected.at)).slice(0, 10) : []
  useTheaContext({
    module: 'vitals',
    screen: 'trend',
    personId,
    entities: [{ type: 'observation_code', id: PRIMARY_CODE[slug], label: typeName }, ...selectedEvents.map((event) => ({ type: 'journal_event', id: event.id, label: event.title }))],
    selection: selected ? { type: 'vital_measurement', id: selected.id, label: `${typeName} ${formatDateTime(selected.at)}` } : null,
    range: { from, to },
    viewText: `${t('nav.title')} › ${typeName}`,
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const Sheet = SHEETS[slug]
  const canWrite = person.canWrite ?? false
  const onMarking = (open: boolean) => {
    setMarking(open)
    setDraft(open && selected ? { start: journalLocalInput(selected.at), end: '', startExact: selected.at } : { start: '', end: '' })
  }
  const compareInputs = compareSeries
    .map((q, index) => {
      const id = compare.filter((c) => others.some((p) => p.id === c))[index]
      const other = others.find((p) => p.id === id)
      return q.data && other ? { label: other.displayName, series: q.data, color: other.color } : null
    })
    .filter((x): x is NonNullable<typeof x> => x !== null)

  return (
    <Page
      title={typeName}
      breadcrumb={
        <>
          <Link to="/vitals">{t('nav.title')}</Link> › {typeName}
        </>
      }
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {canWrite && (
            <Button variant="primary" icon="plus" onClick={() => setSheetOpen(true)}>
              {t('actions.capture')}
            </Button>
          )}
        </>
      }
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      <section className="vit-current" aria-label={t('details.latestMeasurement')}>
        <div className="vit-current-main">
          <span className="small muted">{t('details.latestMeasurement')}</span>
          {overviewItem?.latest ? (
            <button type="button" className="vit-current-reading" onClick={() => select(overviewItem.latest!.id)} title={t('details.openLatest')}>
              <strong className="num">{measurementValue(overviewItem.latest)} <small>{TYPE_UNIT[slug]}</small></strong>
              <span className="small muted">{formatDateTime(overviewItem.latest.at)}{!overviewItem.latest.verified && ` · ${t('details.unverified')}`}</span>
            </button>
          ) : overview.isPending ? <LoadingLine label={t('common:state.loading')} /> : overview.isError ? <span className="small muted">{vitalsError(overview.error, t)}</span> : <span className="small muted">{t('overview.none')}</span>}
        </div>
        <div className="row wrap">
          <Button icon="note" onClick={() => { setContextTab('notes'); openContext() }}>{selected ? t('details.measurementNotes') : t('details.personNotes')}</Button>
          <Button icon="info" onClick={() => { setContextTab('guide'); openContext() }}>{t('guide.action')}</Button>
        </div>
      </section>
      <div className="toolbar vit-toolbar">
        <div className="seg" role="group" aria-label={t('chart.range')}>
          {RANGES.map((r) => (
            <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)}>
              {t(`chart.ranges.${r}`)}
            </button>
          ))}
        </div>
        <div className="seg" role="group" aria-label={t('chart.bucket')}>
          {BUCKETS.map((b) => (
            <button key={b} type="button" aria-pressed={bucket === b} onClick={() => setBucket(b)}>
              {t(`chart.buckets.${b}`)}
            </button>
          ))}
        </div>
        <label className="vit-date-end small muted">
          {t('chart.endDate')}
          <input type="date" className="input" aria-label={t('chart.endDate')} value={to} max={today} onChange={(e) => setEnd(e.target.value)} />
        </label>
      </div>
      {summarySeries.isPending ? <LoadingLine label={t('common:state.loading')} /> : summarySeries.data && Array.isArray(summarySeries.data.components) ? (
        <VitalRangeSummary series={summarySeries.data} slug={slug} from={from} to={to} />
      ) : summarySeries.error ? <p className="small muted">{vitalsError(summarySeries.error, t)}</p> : null}
      {slug !== 'bp' && others.length > 0 && (
        <fieldset className="plain-fieldset vit-compare">
          <legend className="eyebrow">{t('chart.compare')}</legend>
          {others.map((other) => (
            <Checkbox
              key={other.id}
              label={other.displayName}
              checked={compare.includes(other.id)}
              onChange={(e) => setCompare(e.target.checked ? [...compare, other.id] : compare.filter((id) => id !== other.id))}
            />
          ))}
        </fieldset>
      )}

      <Panel className="vit-chart-panel" title={t('chart.title')} actions={<span className="tiny muted">{from ? `${formatDate(from)} – ${formatDate(to)}` : t('chart.allUntil', { date: formatDate(to) })}</span>}>
        <JournalControls showEvents={showEvents} onShowEvents={setShowEvents} canWrite={canWrite} marking={marking} onMarking={onMarking} draft={draft} onDraft={setDraft}
          raw={bucket === 'raw'} hasOwnPoints={series.data?.components.some((component) => component.points.some((point) => point.id != null)) ?? false} />
        {series.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : series.error ? (
          <EmptyState compact error icon="info" title={vitalsError(series.error, t)} />
        ) : series.data ? (
          <>
            <VitalsChart
              type={slug}
              bucket={bucket}
              main={{ label: person.displayName, series: series.data, color: person.color }}
              compare={slug === 'bp' ? [] : compareInputs}
              selectedId={selectedId}
              onSelect={(id) => select(id)}
              rangeFrom={from}
              rangeTo={to}
              journalEvents={showEvents ? events.slice(0, MAX_OVERLAY_EVENTS) : []}
              journalDraft={marking && canWrite ? draftRange(draft) : null}
              onEventOpen={(id) => navigate(journalEventUrl(id))}
              onTimeSelect={marking && canWrite ? (at) => setDraft((current) => advanceDraft(current, at)) : undefined}
            />
            <p className="tiny muted vit-chart-hint">{bucket === 'raw' ? t('chart.rawHint') : t('chart.aggregateHint')}</p>
            {series.data.truncated && <p className="tiny muted">{t('chart.truncated')}</p>}
          </>
        ) : null}
        <JournalEventList key={`${personId}:${from ?? 'all'}:${to}`} events={events} total={journal.data?.total ?? events.length} pending={journal.isPending}
          error={journal.isError} onRetry={() => void journal.refetch()} showEvents={showEvents} personName={person.displayName} />
      </Panel>

      <section className="vit-table">
        <div className="vit-table-head">
          <h2 className="vit-section-title">
            {t('table.title')} {table.data && <span className="muted small">{t('table.count', { count: table.data.total })}</span>}
          </h2>
          <div className="seg" role="group" aria-label={t('table.scope')}>
            <button type="button" aria-pressed={tableScope === 'period'} onClick={() => { setTableScope('period'); setPages(1) }}>{t('table.scopePeriod')}</button>
            <button type="button" aria-pressed={tableScope === 'all'} onClick={() => { setTableScope('all'); setPages(1) }}>{t('table.scopeAll')}</button>
          </div>
        </div>
        <p className="small muted vit-table-hint">{tableScope === 'all' ? t('table.fullHistory') : t('table.periodHistory', { period: from ? `${formatDate(from)} – ${formatDate(to)}` : t('chart.allUntil', { date: formatDate(to) }) })}</p>
        {table.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : table.isError ? (
          <EmptyState compact error icon="info" title={vitalsError(table.error, t)} action={<Button icon="refresh" onClick={() => void table.refetch()}>{t('journal.retry')}</Button>} />
        ) : (
          <Table<Measurement>
            caption={t('table.title')}
            rows={rows}
            rowKey={(m) => m.id}
            selectedKey={selectedId}
            onRowClick={(m) => select(m.id)}
            dense
            empty={
              <EmptyState
                compact
                icon="activity"
                title={tableScope === 'period' ? t('table.emptyPeriod', { type: typeName }) : t('table.empty', { type: typeName })}
                action={
                  tableScope === 'period' ? (
                    <Button onClick={() => { setTableScope('all'); setPages(1) }}>{t('table.scopeAll')}</Button>
                  ) : canWrite ? (
                    <Button variant="primary" onClick={() => setSheetOpen(true)}>
                      {t('actions.captureFirst')}
                    </Button>
                  ) : undefined
                }
              />
            }
            columns={columnsFor(slug, t)}
          />
        )}
        {table.data && table.data.total > PAGE_SIZE && (
          <nav className="vit-pagination" aria-label={t('table.pagination')}>
            <Button icon="chevron-left" size="small" disabled={pages === 1} onClick={() => setPages((p) => Math.max(p - 1, 1))}>{t('table.previous')}</Button>
            <span className="small muted">{t('table.pageCount', { from: (pages - 1) * PAGE_SIZE + 1, to: Math.min(pages * PAGE_SIZE, table.data.total), total: table.data.total })}</span>
            <Button size="small" disabled={pages * PAGE_SIZE >= table.data.total} onClick={() => setPages((p) => p + 1)}>{t('table.next')}</Button>
          </nav>
        )}
      </section>

      <ContextPanel
        selectionKey={selected?.id ?? null}
        initiallyOpen={false}
        active={contextTab}
        onActiveChange={setContextTab}
        tabs={[
          {
            id: 'details',
            content: selected ? (
              <MeasurementDetails key={selected.id} measurement={selected} canWrite={canWrite} onDeleted={() => select(null)} journalEvents={selectedEvents} />
            ) : (
              <TypeSummary slug={slug} total={overviewItem?.count ?? 0} latest={overviewItem?.latest ?? null} />
            ),
          },
          {
            id: 'source',
            content: selected ? <MeasurementSource measurement={selected} /> : <p className="muted small">{t('details.selectHint')}</p>,
          },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel key={selected.id} targetType="vital_measurement" targetId={selected.id} canWrite={canWrite} />
            ) : (
              <div className="stack">
                <h3>{t('details.personNotesTitle', { person: person.displayName })}</h3>
                <p className="muted small">{t('details.personNotesHint')}</p>
                <p className="muted small">{t('details.selectHint')}</p>
                <NotesPanel key={person.id} targetType="person" targetId={person.id} canWrite={canWrite} />
              </div>
            ),
          },
          { id: 'guide', label: t('guide.tab'), content: <MetricGuide slug={slug} /> },
        ]}
      />
      {sheetOpen && <Sheet personId={person.id} onClose={() => setSheetOpen(false)} />}
    </Page>
  )
}

function TypeSummary({ slug, total, latest }: { slug: VitalSlug; total: number; latest: Measurement | null }) {
  const { t } = useTranslation('vitals')
  return (
    <div className="stack">
      <p className="small">{t('details.summary', { count: total, type: t(`types.${slug}`) })}</p>
      {latest && (
        <p className="small">
          {t('details.latest')}: <strong className="num">{measurementText(latest, t)}</strong> · {formatDateTime(latest.at)}
        </p>
      )}
      <p className="muted small">{t('details.selectHint')}</p>
      <p className="tiny muted">{t('details.noThresholds', { n: formatNumber(total) })}</p>
    </div>
  )
}
