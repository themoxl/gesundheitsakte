import { useQueries, useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatNumber, todayIso } from '@/core/format'
import { useLayout } from '@/core/layout/LayoutProvider'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, DateInput, EmptyState, Field, Icon, IconButton, LoadingLine, Panel, PersonBadge, Select } from '@/core/ui'
import { collectDaily, daysIn, groupEcg, inPeriod, isDay, loadEcgTrends, loadVitalSeries, METRICS, METRIC_GROUPS, shiftDay, stats, TYPES, type DailyMetrics, type DatePeriod, type EcgTrend, type Metric, type MetricGroup, type VitalType } from './model'
import { TrendChart } from './TrendChart'
import { AnnotationControls, DayJournal, type DaySelection } from './JournalContext'
import { eventsInPeriod, groupJournalDays, journalCreateLink, journalEventLink, loadJournalEvents, orderedDays, type JournalEvent } from './journal'
import './trends.css'

const PERIODS = [7, 30, 90, 365] as const
type PeriodLength = (typeof PERIODS)[number]

function MetricCard({ metric, points, failed, period, length }: { metric: Metric; points: DailyMetrics[Metric['key']]; failed: boolean; period: DatePeriod; length: PeriodLength }) {
  const { t } = useTranslation('trends')
  const result = stats(points)
  return (
    <Link className="card trends-metric" to={`/vitals/${metric.type}?date=${period.to}&range=${length}`}>
      <span className="trends-metric-name"><span className={`trends-dot trends-color-${metric.color}`} />{t(`metrics.${metric.key}`)}</span>
      {failed ? <span className="muted small">{t('unavailable')}</span> : result ? <>
        <div className="trends-value"><span className="muted small">Ø</span> {formatNumber(result.mean, 1)} <small>{metric.unit}</small></div>
        <span className="small muted">{t('range')}: {formatNumber(result.low, 1)}–{formatNumber(result.high, 1)}</span>
        <span className="trends-coverage"><span>{t('measurements', { count: result.count })}</span><span>{result.days}/{length} {t('days')}</span></span>
      </> : <span className="muted small">{t('noValues')}</span>}
    </Link>
  )
}

function ExamWindow({ date, metrics, period, failed }: { date: string; metrics: DailyMetrics; period: DatePeriod; failed: Set<VitalType> }) {
  const { t } = useTranslation('trends')
  const before = { from: shiftDay(date, -7) < period.from ? period.from : shiftDay(date, -7), to: shiftDay(date, -1) }
  const after = { from: shiftDay(date, 1), to: shiftDay(date, 7) > period.to ? period.to : shiftDay(date, 7) }
  const windows = [{ label: t('window.before'), range: before }, { label: t('window.after'), range: after }]
  return <section className="trends-exam-window stack">
    <h4 className="eyebrow">{t('window.title')}</h4>
    <div className="table-wrap"><table className="table dense">
      <caption className="sr-only">{t('window.title')}</caption>
      <thead><tr><th scope="col">{t('metric')}</th>{windows.map(({ label, range }) => <th key={label} scope="col">
        {label}<span className="muted tiny trends-kind">{range.from <= range.to ? `${formatDate(range.from)} – ${formatDate(range.to)}` : t('window.outside')}</span>
      </th>)}</tr></thead>
      <tbody>{METRICS.filter((metric) => metrics[metric.key].length || failed.has(metric.type)).map((metric) => <tr key={metric.key}>
        <th scope="row">{t(`metrics.${metric.key}`)}</th>
        {windows.map(({ label, range }) => {
          const summary = stats(metrics[metric.key].filter((point) => inPeriod(point.day, range)))
          return <td key={label}>{failed.has(metric.type) ? <span className="muted small">{t('unavailable')}</span> : range.from > range.to ? <span className="muted small">—</span> : summary ? <>
            <strong className="num">Ø {formatNumber(summary.mean, 1)} {metric.unit}</strong><span className="muted tiny trends-kind">n={summary.count} · {summary.days} {t('days')}</span>
          </> : <span className="muted small">{t('noValues')}</span>}</td>
        })}
      </tr>)}</tbody>
    </table></div>
    <p className="muted small">{t('window.hint')}</p>
  </section>
}

function DayDetail({ date, metrics, exams, events, failed, ecgFailed, journalFailed, period }: {
  date: string; metrics: DailyMetrics; exams: EcgTrend[]; events: JournalEvent[]; failed: Set<VitalType>; ecgFailed: boolean; journalFailed: boolean; period: DatePeriod
}) {
  const { t } = useTranslation('trends')
  return <section className="stack trends-day-detail">
    <h3>{formatDate(date)}</h3>
    <div className="trends-day-grid">
      <section>
        <h4 className="eyebrow">{t('day.measurements')}</h4>
        <div className="table-wrap"><table className="table dense trends-day-table">
          <caption className="sr-only">{t('day.measurements')} · {formatDate(date)}</caption>
          <thead><tr><th scope="col">{t('metric')}</th><th scope="col" className="num">{t('mean')}</th><th scope="col" className="num">{t('range')}</th><th className="num" scope="col">n</th></tr></thead>
          <tbody>{METRICS.filter((metric) => metrics[metric.key].some((point) => point.day === date) || failed.has(metric.type)).map((metric) => {
            const point = metrics[metric.key].find((item) => item.day === date)
            return <tr key={metric.key}>
              <th scope="row"><Link to={`/vitals/${metric.type}?date=${date}&range=7`}>{t(`metrics.${metric.key}`)}</Link></th>
              {failed.has(metric.type) ? <td colSpan={3} className="muted">{t('unavailable')}</td> : point ? <>
                <td className="num">{formatNumber(point.mean, 1)} {metric.unit}</td>
                <td className="num">{formatNumber(point.low, 1)}–{formatNumber(point.high, 1)}</td>
                <td className="num">{point.count}</td>
              </> : <td colSpan={3} className="muted">{t('noValues')}</td>}
            </tr>
          })}{!METRICS.some((metric) => metrics[metric.key].some((point) => point.day === date) || failed.has(metric.type)) && <tr><td colSpan={4} className="muted">{t('noValues')}</td></tr>}</tbody>
        </table></div>
      </section>
      <section className="stack">
        <h4 className="eyebrow">{t('day.ecgs')}</h4>
        {ecgFailed ? <p className="muted small">{t('unavailable')}</p> : exams.length === 0 ? <p className="muted small">{t('day.noEcg')}</p> : exams.map((exam) => (
          <Link className="trends-exam" key={exam.id} to={`/ecg/${exam.id}`} data-thea-ref={`ecg_exam:${exam.id}`}>
            <Icon name="activity" /><div><strong>{exam.title}</strong><span className="muted small">{t(`ecg:kind.${exam.kind}`)}</span>
              <span className="trends-exam-values">{exam.heartRateBpm !== null && <span>{formatNumber(exam.heartRateBpm)} /min</span>}{exam.qtcMs !== null && <span>QTc {formatNumber(exam.qtcMs)} ms {exam.qtcMethod && `(${exam.qtcMethod})`}</span>}</span>
            </div><Icon name="chevron-right" />
          </Link>
        ))}
        <Link to="/ecg">{t('day.openArchive')}</Link>
      </section>
    </div>
    <DayJournal events={events} failed={journalFailed} />
    {exams.length > 0 && <ExamWindow date={date} metrics={metrics} period={period} failed={failed} />}
    <p className="muted small trends-explanation">{t('day.disclaimer')}</p>
  </section>
}

/** A calendar day is not an entity: sources and notes must point to an existing record. */
function DaySources({ date, metrics, exams, events }: { date: string; metrics: DailyMetrics; exams: EcgTrend[]; events: JournalEvent[] }) {
  const { t } = useTranslation('trends')
  const available = METRICS.filter((metric) => metrics[metric.key].some((point) => point.day === date))
  return <section className="stack trends-day-detail">
    <h3>{formatDate(date)}</h3><p className="muted small">{t('day.sourceHint')}</p>
    {available.map((metric) => <Link className="trends-source" key={metric.key} to={`/vitals/${metric.type}?date=${date}&range=7`}><Icon name="activity" />{t(`metrics.${metric.key}`)}<Icon name="chevron-right" /></Link>)}
    {exams.map((exam) => <Link className="trends-source" key={`ecg:${exam.id}`} to={`/ecg/${exam.id}`}><Icon name="document" />{exam.title}<Icon name="chevron-right" /></Link>)}
    {events.map((event) => <Link className="trends-source" key={`journal:${event.id}`} to={journalEventLink(event.id)}><Icon name="calendar" />{event.title}<Icon name="chevron-right" /></Link>)}
    {!available.length && !exams.length && !events.length && <p className="muted small">{t('day.noSources')}</p>}
  </section>
}

function DayNotes({ date, metrics, exams, events, canWrite }: { date: string; metrics: DailyMetrics; exams: EcgTrend[]; events: JournalEvent[]; canWrite: boolean }) {
  const { t } = useTranslation('trends')
  const targets = [
    ...exams.map((exam) => ({ key: `ecg:${exam.id}`, type: 'ecg_exam', id: exam.id, label: `${t('panels.ecg')}: ${exam.title}` })),
    ...events.map((event) => ({ key: `journal:${event.id}`, type: 'journal_event', id: event.id, label: `${t('journal.card')}: ${event.title}` })),
  ]
  const [pickedTarget, setPickedTarget] = useState('')
  const target = targets.find((item) => item.key === pickedTarget) ?? (targets.length === 1 ? targets[0] : undefined)
  const measurementTypes = new Map(METRICS.filter((metric) => metrics[metric.key].some((point) => point.day === date)).map((metric) => [metric.type, metric]))
  return <section className="stack trends-day-detail">
    <h3>{formatDate(date)}</h3><p className="small muted">{t('day.noteHint')}</p>
    {targets.length > 0 && <Field label={t('day.noteTarget')}><Select value={target?.key ?? ''} placeholder={t('day.chooseRecord')} options={targets.map((item) => ({ value: item.key, label: item.label }))} onChange={(event) => setPickedTarget(event.target.value)} /></Field>}
    {target && <NotesPanel key={target.key} targetType={target.type} targetId={target.id} canWrite={canWrite} />}
    {measurementTypes.size > 0 && <div className="stack"><h4>{t('day.measurementNotes')}</h4><p className="muted small">{t('day.measurementNoteHint')}</p>{[...measurementTypes].map(([type, metric]) => <Link key={type} to={`/vitals/${type}?date=${date}&range=7`}>{type === 'bp' ? t('panels.bp') : t(`metrics.${metric.key}`)}</Link>)}</div>}
    {canWrite && <Link className="btn" to={journalCreateLink({ from: date, to: date })}><Icon name="plus" />{t('day.addDayNote')}</Link>}
  </section>
}

function PersonTrends({ personId, personName, personColor, initialDay, canWrite }: { personId: string; personName: string; personColor?: string | null; initialDay: string | null; canWrite: boolean }) {
  const { t } = useTranslation('trends')
  const { openContext } = useLayout()
  const today = todayIso()
  const anchor = isDay(initialDay) && initialDay <= today ? initialDay : null
  const [length, setLength] = useState<PeriodLength>(anchor ? 30 : 90)
  const [end, setEnd] = useState(anchor ? (shiftDay(anchor, 14) < today ? shiftDay(anchor, 14) : today) : today)
  const [picked, setPicked] = useState<string | null>(anchor)
  const [annotation, setAnnotation] = useState<DaySelection | null>(null)
  const [category, setCategory] = useState<MetricGroup | 'all'>('all')
  const [contextTab, setContextTab] = useState('details')
  const period = useMemo((): DatePeriod => ({ from: shiftDay(end, -(length - 1)), to: end }), [end, length])
  const allDays = useMemo(() => daysIn(period), [period])
  const queries = useQueries({ queries: TYPES.map((type) => ({
    queryKey: ['vitals', 'trends-dashboard', personId, type, period.from, period.to], queryFn: () => loadVitalSeries(personId, type, period),
  })) })
  const ecg = useQuery({ queryKey: ['ecg', 'trends-dashboard', personId, period.from, period.to], queryFn: () => loadEcgTrends(personId, period) })
  const journal = useQuery({ queryKey: ['journal', 'trends-dashboard', personId, period.from, period.to], queryFn: () => loadJournalEvents(personId, period) })
  const pending = queries.some((query) => query.isPending) || ecg.isPending || journal.isPending
  const failed = new Set(TYPES.filter((_type, index) => queries[index].isError))
  const daily = collectDaily(Object.fromEntries(TYPES.map((type, index) => [type, queries[index].isError ? undefined : queries[index].data])), period)
  const chartMetrics = Object.fromEntries(METRICS.map((metric) => [metric.key, category === 'all' || metric.group === category ? daily[metric.key] : []])) as DailyMetrics
  const exams = (ecg.isError ? [] : ecg.data?.items ?? []).filter((exam) => exam.personId === personId && inPeriod(exam.performedOn, period))
  const byDay = groupEcg(exams)
  const events = useMemo(() => eventsInPeriod(journal.isError ? [] : journal.data?.items ?? [], personId, period), [journal.isError, journal.data, personId, period])
  const eventsByDay = useMemo(() => groupJournalDays(events, period), [events, period])
  const measuredDays = new Set(Object.values(daily).flatMap((points) => points.map((point) => point.day)))
  const chartMeasuredDays = new Set(Object.values(chartMetrics).flatMap((points) => points.map((point) => point.day)))
  const availableDays = [...new Set([...measuredDays, ...byDay.keys(), ...eventsByDay.keys()])].sort()
  const chosen = picked && inPeriod(picked, period) ? picked : availableDays.at(-1) ?? end
  const hasSelection = picked !== null && inPeriod(picked, period)
  const dayExams = byDay.get(chosen) ?? []
  const dayEvents = eventsByDay.get(chosen) ?? []
  const totalEcg = ecg.data?.total ?? 0
  const totalJournal = journal.data?.total ?? 0
  const activeAnnotation = annotation && inPeriod(annotation.first, period) && inPeriod(annotation.last, period) ? annotation : null
  const isEmpty = !pending && availableDays.length === 0
  const chartExams = category === 'all' || category === 'circulation' ? exams : []
  const chartEmpty = !Object.values(chartMetrics).some((points) => points.length > 0) && !chartExams.length && !events.length
  const partialError = failed.size > 0 || ecg.isError || journal.isError
  useTheaContext({ module: 'trends', screen: 'longitudinal', personId, range: period,
    entities: [...METRICS.flatMap((metric) => {
      const code = queries[TYPES.indexOf(metric.type)].data?.components.find((item) => item.key === metric.component)?.code
      return code ? [{ type: 'observation_code', id: code, label: t(`metrics.${metric.key}`) }] : []
    }), ...dayExams.slice(0, 15).map((exam) => ({ type: 'ecg_exam', id: exam.id, label: exam.title })), ...dayEvents.slice(0, 15).map((event) => ({ type: 'journal_event', id: event.id, label: event.title }))],
    selection: dayExams.length === 1 ? { type: 'ecg_exam', id: dayExams[0].id, label: dayExams[0].title } : dayEvents.length === 1 ? { type: 'journal_event', id: dayEvents[0].id, label: dayEvents[0].title } : null,
    viewText: t('nav.title') })

  function movePeriod(delta: number) {
    const newEnd = shiftDay(end, delta * length)
    setEnd(newEnd > today ? today : newEnd)
    setPicked(null)
    setAnnotation(null)
  }

  function chooseDay(day: string) {
    if (!isDay(day) || !inPeriod(day, period)) return
    setPicked(day)
    if (activeAnnotation) setAnnotation({ ...activeAnnotation, last: day })
    else {
      setContextTab('details')
      openContext()
    }
  }

  return <Page title={t('nav.title')} actions={<PersonBadge name={personName} color={personColor} />}>
    <div className="stack trends-page">
      <AreaNavButton>{t('navigation')}</AreaNavButton>
      <p className="muted trends-intro">{t('intro')}</p>
      <div className="trends-toolbar">
        <div className="seg" role="group" aria-label={t('period.label')}>{PERIODS.map((days) => <button key={days} type="button" aria-pressed={length === days} onClick={() => { setLength(days); setAnnotation(null) }}>{t(`period.${days}`)}</button>)}</div>
        <div className="row wrap trends-period-controls">
          <IconButton icon="chevron-left" label={t('period.previous')} onClick={() => movePeriod(-1)} />
          <span className="num">{formatDate(period.from)} – {formatDate(period.to)}</span>
          <IconButton icon="chevron-right" label={t('period.next')} disabled={end >= today} onClick={() => movePeriod(1)} />
          <Field label={t('period.end')} className="trends-end"><DateInput value={end} max={today} onValueChange={(day) => { if (isDay(day) && day <= today) { setEnd(day); setPicked(null); setAnnotation(null) } }} /></Field>
          {end !== today && <Button size="small" onClick={() => { setEnd(today); setPicked(null); setAnnotation(null) }}>{t('period.today')}</Button>}
        </div>
      </div>
      {pending ? <LoadingLine label={t('common:state.loading')} /> : <>
        {partialError && <div className="note-strip info" role="alert"><Icon name="info" /><span>{t('partialError')} {queries.find((query) => query.isError)?.error ? errorMessage(queries.find((query) => query.isError)?.error, t) : ecg.isError ? errorMessage(ecg.error, t) : errorMessage(journal.error, t)}</span><Button size="small" onClick={() => { queries.forEach((query) => { if (query.isError) void query.refetch() }); if (ecg.isError) void ecg.refetch(); if (journal.isError) void journal.refetch() }}>{t('retry')}</Button></div>}
        <div className="seg trends-category" role="group" aria-label={t('groups.label')}>{(['all', ...METRIC_GROUPS] as const).map((group) => <button key={group} type="button" aria-pressed={category === group} onClick={() => setCategory(group)}>{t(`groups.${group}`)}</button>)}</div>
        {METRIC_GROUPS.filter((group) => category === 'all' || category === group).map((group) => <section key={group} className="stack trends-metric-group">
          <h3>{t(`groups.${group}`)}</h3><div className="trends-metrics">
          {METRICS.filter((metric) => metric.group === group).map((metric) => <MetricCard key={metric.key} metric={metric} points={daily[metric.key]} failed={failed.has(metric.type)} period={period} length={length} />)}
          {group === 'circulation' && <Link className="card trends-metric" to="/ecg"><span className="trends-metric-name"><Icon name="activity" />{t('ecgCard')}</span>{ecg.isError ? <span className="muted small">{t('unavailable')}</span> : <>
            <div className="trends-value">{formatNumber(totalEcg, 0)}</div><span className="small muted">{t('examCount', { count: totalEcg })}</span><span className="small muted">{byDay.size} {t('days')}</span>
          </>}</Link>}
          </div>
        </section>)}
        <div className="trends-journal-summary row wrap">
          <Link className="card trends-metric" to="/journal"><span className="trends-metric-name"><span className="trends-dot trends-color-5" />{t('journal.card')}</span>{journal.isError ? <span className="muted small">{t('unavailable')}</span> : <>
            <div className="trends-value">{formatNumber(totalJournal, 0)}</div><span className="small muted">{t('journal.count', { count: totalJournal })}</span><span className="small muted">{eventsByDay.size} {t('days')}</span>
          </>}</Link>
        </div>
        {canWrite && <AnnotationControls selectedDay={chosen} period={period} selection={activeAnnotation} onSelection={setAnnotation} />}
        <section className="trends-day-picker row wrap"><strong>{t('day.title')}</strong><DateInput aria-label={t('day.choose')} value={chosen} min={period.from} max={period.to} onValueChange={(value) => { if (value) chooseDay(value) }} /><Button icon="panel-right" onClick={() => { setPicked(chosen); setContextTab('details'); openContext() }}>{t('day.openDetails')}</Button></section>
        {isEmpty ? <EmptyState icon="timeline" title={t(partialError ? 'empty.error' : 'empty.title')} text={t(partialError ? 'empty.errorText' : 'empty.text')} action={<Button onClick={() => { setLength(365); setAnnotation(null) }} disabled={length === 365}>{t('empty.expand')}</Button>} /> : <>
          <Panel title={t('chartTitle')} actions={<span className="muted small">{t('coverage', { measured: chartMeasuredDays.size, days: allDays.length })}</span>}>
            {chartEmpty ? <EmptyState compact icon="activity" title={t('groups.empty')} /> : <TrendChart key={`${period.from}:${period.to}:${category}`} metrics={chartMetrics} exams={chartExams} events={events} marked={activeAnnotation && orderedDays(activeAnnotation.first, activeAnnotation.last)} period={period} chosen={chosen} onChoose={chooseDay} />}
            <div className="trends-chart-foot"><span className="small muted">{t('chartHint')} {events.length > 0 && t('journal.chartHint')}</span>{totalEcg > exams.length && <span className="small muted">{t('limited', { shown: exams.length, total: totalEcg })}</span>}{totalJournal > events.length && <span className="small muted">{t('journal.limited', { shown: events.length, total: totalJournal })}</span>}</div>
          </Panel>
        </>}
        {!isEmpty && <>
          {exams.length > 0 && <Panel title={t('examTitle')}>
            <div className="table-wrap trends-exam-table"><table className="table dense"><thead><tr><th scope="col">{t('date')}</th><th scope="col">{t('panels.ecg')}</th><th scope="col" className="num">{t('metrics.ecgHeartRate')}</th><th scope="col" className="num">QTc</th></tr></thead><tbody>
              {exams.map((exam) => <tr key={exam.id} aria-selected={exam.performedOn === chosen}>
                <td><button className="text-btn" onClick={() => chooseDay(exam.performedOn)}>{formatDate(exam.performedOn)}</button></td>
                <td><Link to={`/ecg/${exam.id}`}>{exam.title}</Link><span className="muted tiny trends-kind">{t(`ecg:kind.${exam.kind}`)}</span></td>
                <td className="num">{exam.heartRateBpm == null ? '—' : `${formatNumber(exam.heartRateBpm)} /min`}</td>
                <td className="num">{exam.qtcMs == null ? '—' : `${formatNumber(exam.qtcMs)} ms`}{exam.qtcMethod && <span className="muted tiny trends-kind">{exam.qtcMethod}</span>}</td>
              </tr>)}
            </tbody></table></div>
          </Panel>}
        </>}
        <p className="muted small trends-explanation">{t('method')}</p>
      </>}
      <div className="row wrap"><Link to="/vitals">{t('openVitals')}</Link><span className="muted">·</span><Link to="/ecg">{t('day.openArchive')}</Link><span className="muted">·</span><Link to="/journal">{t('journal.open')}</Link></div>
    </div>
    {!pending && hasSelection && <ContextPanel active={contextTab} onActiveChange={setContextTab} selectionKey={activeAnnotation ? null : chosen} initiallyOpen={false} tabs={[
      { id: 'details', content: <DayDetail date={chosen} metrics={daily} exams={dayExams} events={dayEvents} failed={failed} ecgFailed={ecg.isError} journalFailed={journal.isError} period={period} /> },
      { id: 'source', content: <DaySources date={chosen} metrics={daily} exams={dayExams} events={dayEvents} /> },
      { id: 'notes', content: <DayNotes key={chosen} date={chosen} metrics={daily} exams={dayExams} events={dayEvents} canWrite={canWrite} /> },
    ]} />}
  </Page>
}

function NoPerson() {
  const { t } = useTranslation('trends')
  useTheaContext({ module: 'trends', screen: 'longitudinal', personId: null, viewText: t('nav.title') })
  return <Page title={t('nav.title')}><EmptyState icon="users" title={t('noPerson')} /></Page>
}

export default function TrendsPage() {
  const { person } = useActivePerson()
  const [params] = useSearchParams()
  if (!person) return <NoPerson />
  const date = params.get('date')
  return <PersonTrends key={`${person.id}:${date ?? ''}`} personId={person.id} personName={person.displayName} personColor={person.color} initialDay={date} canWrite={person.canWrite} />
}
