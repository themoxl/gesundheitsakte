/** One report, many laboratory parameters. Thea resolves the confirmed measurements on the server;
 * only a person, a date range and a question are sent here. Each report has its own conversation. */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { EgressPreviewDialog, aiErrorMessage, type AiPreview } from '@/core/ai'
import { api, apiFetch, unwrap, ApiError, errorMessage } from '@/core/api'
import { formatDate, formatDateTime, todayIso } from '@/core/format'
import { notesKeys, type NoteRead } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { askPreview, cancelAsk, getStatus, streamAsk, theaKeys, type AskEvent } from '@/core/thea/api'
import { Markdown } from '@/core/thea/Markdown'
import { sourceLabel, sourceUrl } from '@/core/thea/links'
import { toContextBody } from '@/core/thea/useTheaContext'
import type { TheaContextBody, TheaSource } from '@/core/thea/types'
import { Badge, Button, DateInput, EmptyState, Field, Icon, LoadingLine, Panel, PersonBadge, Textarea, useToast } from '@/core/ui'
import Recommendations from './Recommendations'
import { yearsAgoIso } from './units'
import './report.css'

const REPORT_TAG = 'Laborbericht'
const NOTE_LIMIT = 20000
type Range = { from: string | null; to: string | null }
export interface ReportScope {
  total: number
  included: number
  omitted: number
  parameters: number
  includedParameters: number
  dates: number
  includedDates?: number
  from: string | null
  to: string | null
}
type TurnStatus = 'streaming' | 'done' | 'refused' | 'cancelled' | 'error'
interface Turn {
  id: string
  question: string
  text: string
  sources: TheaSource[]
  warnings: string[]
  status: TurnStatus
}
interface Report {
  id: string
  threadId: string
  context: TheaContextBody
  scope: ReportScope
  turns: Turn[]
  createdAt: string
}
interface ReportRun {
  controller: AbortController
  reportId: string
  threadId: string
  context: TheaContextBody
  scope: ReportScope
  question: string
  turnId: string
  initial: boolean
  started: boolean
  runId?: string
}

function validDate(value: string | null): string | null {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) ? value : null
}

/** Coverage is read from the same server-side selection policy Thea uses, not the visible matrix. */
async function loadScope(personId: string, range: Range, signal: AbortSignal): Promise<ReportScope> {
  const query = new URLSearchParams({ person_id: personId })
  if (range.from) query.set('date_from', range.from)
  if (range.to) query.set('date_to', range.to)
  const response = await apiFetch(`/api/v1/labs/report/scope?${query}`, { signal })
  const data = await response.json() as Partial<ReportScope>
  if (![data.total, data.included, data.omitted, data.parameters, data.includedParameters, data.dates].every((n) => typeof n === 'number' && n >= 0)) {
    throw new Error('Invalid report coverage')
  }
  return data as ReportScope
}

function scopeLabel(scope: ReportScope) {
  return scope.from && scope.to ? (scope.from === scope.to ? formatDate(scope.from) : `${formatDate(scope.from)} – ${formatDate(scope.to)}`) : '–'
}

function ScopeSummary({ scope }: { scope: ReportScope }) {
  const { t } = useTranslation('labs')
  return (
    <div className="lab-report-scope">
      <div className="lab-report-stat-grid">
        <div><span>{t('report.measurements')}</span><strong className="num">{scope.included}<small> / {scope.total}</small></strong></div>
        <div><span>{t('report.parameters')}</span><strong className="num">{scope.includedParameters}<small> / {scope.parameters}</small></strong></div>
        <div><span>{t('report.dates')}</span><strong className="num">{scope.includedDates ?? scope.dates}{scope.includedDates !== undefined && scope.includedDates !== scope.dates && <small> / {scope.dates}</small>}</strong></div>
        <div><span>{t('report.dataRange')}</span><strong className="lab-report-period num">{scopeLabel(scope)}</strong></div>
      </div>
      {scope.omitted ? (
        <p className="lab-report-caveat" role="status"><Icon name="info" /> {t('report.omitted', { count: scope.omitted })}</p>
      ) : scope.total > 0 ? <p className="small muted">{t('report.coverageComplete')}</p> : null}
    </div>
  )
}

function SourceList({ sources }: { sources: TheaSource[] }) {
  const { t } = useTranslation('labs')
  if (!sources.length) return null
  return <details className="lab-report-sources">
    <summary>{t('report.sources', { count: sources.length })}</summary>
    <p className="tiny muted">{t('report.sourceHint')}</p>
    <div className="thea-sources">{sources.map((source) => {
      const url = sourceUrl(source)
      const label = sourceLabel(source)
      const key = `${source.id}:${source.ref.type}:${source.ref.id}`
      return url?.startsWith('/') && !url.startsWith('//') && !url.includes('\\')
        ? <a key={key} className="thea-source" href={url} target="_blank" rel="noopener noreferrer" title={source.locator ?? undefined}>{label}</a>
        : <span key={key} className="thea-source">{label}</span>
    })}</div>
  </details>
}

function Answer({ turn, initial }: { turn: Turn; initial: boolean }) {
  const { t } = useTranslation('labs')
  return <div className="lab-report-turn">
    {!initial && <div className="lab-report-question"><span className="eyebrow">{t('report.yourQuestion')}</span><p>{turn.question}</p></div>}
    <div className="lab-report-answer">
      {!turn.text && turn.status === 'streaming' && <LoadingLine label={t('report.generating')} />}
      {turn.text && <Markdown text={turn.text} streaming={turn.status === 'streaming'} className="lab-report-markdown" />}
      {turn.warnings.length > 0 && <div className="lab-report-warnings" role="status"><strong>{t('report.warnings')}</strong><ul>{turn.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></div>}
      <SourceList sources={turn.sources} />
      {turn.status !== 'done' && turn.status !== 'streaming' && <Badge tone="info">{t(`report.status.${turn.status}`)}</Badge>}
    </div>
  </div>
}

function SavedReports({ personId, open }: { personId: string; open: boolean }) {
  const { t } = useTranslation('labs')
  const [offset, setOffset] = useState(0)
  const notes = useQuery({
    queryKey: notesKeys.page({ personId, targetType: 'person', tag: REPORT_TAG, offset }),
    queryFn: () => unwrap(api.GET('/api/v1/notes', { params: { query: { person_id: personId, target_type: 'person', tag: REPORT_TAG, order: 'newest', limit: 25, offset } } })),
    enabled: open,
  })
  if (!open) return null
  if (notes.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (notes.isError) return <EmptyState error icon="alert" title={errorMessage(notes.error, t)} action={<Button onClick={() => void notes.refetch()}>{t('common:actions.retry')}</Button>} />
  if (!notes.data?.items?.length) return <p className="small muted">{t('report.historyEmpty')}</p>
  return <div className="stack">
    {notes.data.items.map((note) => <SavedReport key={note.id} note={note} />)}
    <div className="row wrap">
      {offset > 0 && <Button size="small" onClick={() => setOffset((n) => Math.max(0, n - 25))}>{t('report.previous')}</Button>}
      {offset + notes.data.items.length < notes.data.total && <Button size="small" onClick={() => setOffset((n) => n + 25)}>{t('report.next')}</Button>}
    </div>
  </div>
}

function SavedReport({ note }: { note: NoteRead }) {
  const { t } = useTranslation('labs')
  return <details className="lab-report-saved-item">
    <summary>{t('report.savedOn', { date: formatDateTime(note.createdAt) })}</summary>
    <Markdown text={note.text} className="lab-report-markdown" />
    <Link className="btn small" to={`/notes?note=${encodeURIComponent(note.id)}`}>{t('report.openNote')}</Link>
  </details>
}

/** General person notes contain the report, date range and source trail. They are never automatically saved. */
function noteText(report: Report, t: TFunction<'labs'>) {
  const summary = [
    `${t('report.title')} · ${formatDateTime(report.createdAt)}`,
    `${t('report.dataRange')}: ${scopeLabel(report.scope)}`,
    `${t('report.measurements')}: ${report.scope.included}/${report.scope.total}`,
    `${t('report.parameters')}: ${report.scope.includedParameters}/${report.scope.parameters}`,
    report.scope.omitted ? t('report.omitted', { count: report.scope.omitted }) : t('report.coverageComplete'),
    t('report.aiNotice'),
  ].join('\n')
  const body = report.turns.filter((turn) => turn.status === 'done').map((turn, index) => [
    index > 0 ? `## ${t('report.yourQuestion')}: ${turn.question}` : '',
    turn.text,
    ...turn.warnings,
    turn.sources.length ? `### ${t('report.sources', { count: turn.sources.length })}\n` + turn.sources.map((s) => `- ${sourceLabel(s)}${sourceUrl(s) ? ` (${sourceUrl(s)})` : ''}`).join('\n') : '',
  ].filter(Boolean).join('\n\n')).join('\n\n')
  return `${summary}\n\n${body}`
}

function PersonReport({ person, initialRange, initialObservationId, initialManualOpen }: {
  person: Person; initialRange: Range; initialObservationId?: string; initialManualOpen?: boolean
}) {
  const { t } = useTranslation('labs')
  const notify = useToast()
  const queryClient = useQueryClient()
  const [range, setRange] = useState<Range>(initialRange)
  const [manualOpen, setManualOpen] = useState(Boolean(initialManualOpen || initialObservationId))
  const [historyOpen, setHistoryOpen] = useState(false)
  const [report, setReport] = useState<Report | null>(null)
  const [question, setQuestion] = useState('')
  const [phase, setPhase] = useState<'idle' | 'setup' | 'preview' | 'streaming'>('idle')
  const [preview, setPreview] = useState<AiPreview | null>(null)
  const [runText, setRunText] = useState('')
  const [failure, setFailure] = useState('')
  const [saving, setSaving] = useState(false)
  const [savedTurnCount, setSavedTurnCount] = useState(0)
  const runRef = useRef<ReportRun | null>(null)
  const turnSequence = useRef(0)
  const aliveRef = useRef(true)
  const invalid = Boolean(range.from && range.to && range.from > range.to)
  const scope = useQuery({
    queryKey: ['labs', 'report-scope', person.id, range.from, range.to, person.dataVersion],
    queryFn: ({ signal }) => loadScope(person.id, range, signal), enabled: !invalid,
  })
  const ai = useQuery({ queryKey: theaKeys.status(person.id), queryFn: () => getStatus(person.id) })
  const aiReady = ai.data?.enabled !== false && (ai.data?.ai === 'lokal' || ai.data?.ai === 'cloud')
  const busy = phase !== 'idle'
  const context = toContextBody({ module: 'labs', screen: 'report', personId: person.id, range, viewText: t('report.viewText') })
  // The separate report mode is only used for explicit report requests. The ordinary dock's chat keeps its context.
  useTheaContext({ module: 'labs', screen: 'list', personId: person.id, range, viewText: t('report.viewText') })

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
      const run = runRef.current
      runRef.current = null
      run?.controller.abort()
      if (run?.runId) void cancelAsk(run.runId).catch(() => undefined)
    }
  }, [])

  const isLive = (run: ReportRun) => aliveRef.current && runRef.current === run && !run.controller.signal.aborted
  function patchTurn(run: ReportRun, update: (turn: Turn) => Turn) {
    setReport((current) => current && current.id === run.reportId ? { ...current, turns: current.turns.map((turn) => turn.id === run.turnId ? update(turn) : turn) } : current)
  }

  function onEvent(run: ReportRun, event: AskEvent) {
    // Abort may race the "status" event. If the server just registered a run, cancel it as well.
    if (event.event === 'status' && event.data.runId) {
      run.runId = event.data.runId
      if (!isLive(run)) void cancelAsk(run.runId).catch(() => undefined)
    }
    if (!isLive(run)) return
    if ((event.event === 'status' || event.event === 'done') && event.data.threadId) {
      run.threadId = event.data.threadId
      setReport((current) => current && current.id === run.reportId ? { ...current, threadId: run.threadId } : current)
    }
    switch (event.event) {
      case 'status': setRunText(event.data.text ?? ''); break
      case 'delta': patchTurn(run, (turn) => ({ ...turn, text: turn.text + event.data.text })); break
      case 'sources': patchTurn(run, (turn) => ({ ...turn, sources: event.data })); break
      case 'warning': patchTurn(run, (turn) => ({ ...turn, warnings: [...turn.warnings, event.data.text] })); break
      case 'done': patchTurn(run, (turn) => ({ ...turn, status: event.data.status })); break
      case 'error':
        setFailure(aiErrorMessage(new ApiError(400, event.data.code, event.data.message), t))
        patchTurn(run, (turn) => ({ ...turn, status: 'error' }))
        break
      // The orderable chat cards are managed in Thea's conversation. This report never applies a suggestion.
      case 'card': break
    }
  }

  async function submit(run: ReportRun, approved: AiPreview | null) {
    if (!isLive(run)) return
    run.started = true
    setPreview(null)
    setPhase('streaming')
    setRunText('')
    const turn: Turn = { id: run.turnId, question: run.question, text: '', sources: [], warnings: [], status: 'streaming' }
    if (run.initial) {
      setReport({ id: run.reportId, threadId: run.threadId, context: run.context, scope: run.scope, turns: [turn], createdAt: new Date().toISOString() })
      setSavedTurnCount(0)
      setQuestion('')
    } else {
      setReport((current) => current && current.id === run.reportId ? { ...current, turns: [...current.turns, turn] } : current)
      setQuestion('')
    }
    try {
      await streamAsk({ context: run.context, message: run.question, threadId: run.threadId || null, previewId: approved?.id ?? null, previewSha256: approved?.sha256 ?? null },
        (event) => onEvent(run, event), run.controller.signal)
      if (isLive(run)) patchTurn(run, (current) => current.status === 'streaming' ? { ...current, status: 'error' } : current)
    } catch (error) {
      if (isLive(run)) {
        setFailure(aiErrorMessage(error, t))
        patchTurn(run, (current) => ({ ...current, status: 'error' }))
      }
    } finally {
      if (isLive(run)) {
        runRef.current = null
        setPhase('idle')
        setRunText('')
        void queryClient.invalidateQueries({ queryKey: ['thea', 'threads'] })
      }
    }
  }

  async function start(initial: boolean, text?: string) {
    if (runRef.current || !aiReady || (initial && (!scope.data?.included || invalid || scope.isFetching))) return
    if (!initial && (!report?.threadId || report.turns[0]?.status !== 'done' || !text?.trim())) return
    const turnId = String(++turnSequence.current)
    const run: ReportRun = {
      controller: new AbortController(), threadId: initial ? '' : report!.threadId, reportId: initial ? turnId : report!.id,
      context: initial ? context : report!.context, scope: initial ? scope.data! : report!.scope,
      question: initial ? t('report.prompt') : text!.trim(), turnId, initial, started: false,
    }
    runRef.current = run
    setFailure('')
    setPhase('setup')
    try {
      if (ai.data?.ai === 'cloud') {
        const result = await askPreview({ context: run.context, message: run.question, threadId: run.threadId || null })
        if (!isLive(run)) return
        if (!result.threadId || (run.threadId && result.threadId !== run.threadId)) throw new Error(t('report.threadError'))
        run.threadId = result.threadId
        setPreview(result.preview)
        setPhase('preview')
      } else {
        await submit(run, null)
      }
    } catch (error) {
      if (isLive(run)) {
        runRef.current = null
        setFailure(aiErrorMessage(error, t))
        setPhase('idle')
        setPreview(null)
      }
    }
  }

  function cancel() {
    const run = runRef.current
    runRef.current = null
    run?.controller.abort()
    if (run?.runId) void cancelAsk(run.runId).catch(() => undefined)
    if (run?.started) patchTurn(run, (turn) => turn.status === 'streaming' ? { ...turn, status: 'cancelled' } : turn)
    setPreview(null)
    setRunText('')
    setPhase('idle')
  }

  async function save() {
    if (!person.canWrite || !report || report.turns[0]?.status !== 'done' || saving || busy) return
    setSaving(true)
    setFailure('')
    const text = noteText(report, t)
    if (text.length > NOTE_LIMIT) {
      setFailure(t('report.noteLimit'))
      setSaving(false)
      return
    }
    try {
      await unwrap(api.POST('/api/v1/notes', { body: { targetType: 'person', targetId: person.id, text, level: 'info', tags: [REPORT_TAG] } }))
      setSavedTurnCount(report.turns.filter((turn) => turn.status === 'done').length)
      notify(t('report.saved'))
      setHistoryOpen(true)
      await queryClient.invalidateQueries({ queryKey: notesKeys.all })
    } catch (error) {
      setFailure(errorMessage(error, t))
    } finally {
      setSaving(false)
    }
  }

  const readyReport = report?.turns[0]?.status === 'done'
  const allRange = !range.from && !range.to
  const reportDifferent = report && JSON.stringify(report.context.range) !== JSON.stringify(context.range)
  const coverageDifferent = report && scope.data && (scope.data.total !== report.scope.total || scope.data.included !== report.scope.included || scope.data.parameters !== report.scope.parameters || scope.data.dates !== report.scope.dates)
  const successfulTurnCount = report?.turns.filter((turn) => turn.status === 'done').length ?? 0
  return <div className="lab-report-page">
    <Panel title={<span className="lab-report-title"><Icon name="sparkle" />{t('report.title')}</span>} actions={<PersonBadge name={person.displayName} color={person.color} />}>
      <p className="lab-report-intro">{t('report.intro')}</p>
      <div className="lab-report-options">
        <div className="seg" aria-label={t('report.range')}>
          <button type="button" aria-pressed={allRange} onClick={() => setRange({ from: null, to: null })} disabled={busy}>{t('report.all')}</button>
          <button type="button" onClick={() => setRange({ from: yearsAgoIso(1), to: todayIso() })} disabled={busy}>{t('report.year')}</button>
          <button type="button" onClick={() => setRange({ from: yearsAgoIso(5), to: todayIso() })} disabled={busy}>{t('report.years')}</button>
        </div>
        <div className="lab-report-dates">
          <Field label={t('report.from')}><DateInput value={range.from} max={range.to ?? undefined} onValueChange={(from) => setRange((r) => ({ ...r, from }))} disabled={busy} /></Field>
          <Field label={t('report.to')} error={invalid ? t('report.invalidRange') : undefined}><DateInput value={range.to} min={range.from ?? undefined} onValueChange={(to) => setRange((r) => ({ ...r, to }))} disabled={busy} /></Field>
        </div>
      </div>
      {!invalid && scope.isPending && <LoadingLine label={t('report.loadingScope')} />}
      {!invalid && scope.isError && <EmptyState compact error icon="alert" title={t('report.scopeError')} text={errorMessage(scope.error, t)} action={<Button onClick={() => void scope.refetch()}>{t('common:actions.retry')}</Button>} />}
      {!invalid && scope.data && <ScopeSummary scope={scope.data} />}
      {!invalid && scope.data?.total === 0 && <EmptyState compact icon="flask" title={t('report.empty')} text={t('report.emptyHint')} />}
      <div className="lab-report-generate">
        <div className="lab-report-provider">
          {ai.isPending ? <span className="muted small">{t('report.checkingAi')}</span> : aiReady ? <>
            <Badge tone={ai.data?.ai === 'cloud' ? 'info' : 'ok'}>{ai.data?.ai === 'cloud' ? t('report.cloud') : t('report.local')}</Badge>
            <span className="small muted">{[ai.data?.provider, ai.data?.model].filter(Boolean).join(' · ')}</span>
          </> : <span className="small muted">{t(ai.data?.ai === 'gesperrt' ? 'report.blocked' : 'report.noAi')} <Link to="/settings">{t('report.settings')}</Link></span>}
        </div>
        <Button variant="primary" icon="sparkle" disabled={!aiReady || !scope.data?.included || invalid || scope.isFetching || busy || saving} onClick={() => void start(true)}>{report ? t('report.newReport') : t('report.generate')}</Button>
      </div>
      <p className="tiny muted">{t('report.aiNotice')} {ai.data?.ai === 'cloud' && t('report.cloudNotice')}</p>
    </Panel>
    {busy && <div className="lab-report-progress" role="status"><span><span className="spinner" />{runText || t(phase === 'preview' ? 'report.waitingPreview' : 'report.generating')}</span><Button onClick={cancel} size="small">{t('common:actions.cancel')}</Button></div>}
    {failure && <div className="note-strip info" role="alert"><Icon name="info" /><p>{failure}</p></div>}
    {report && <Panel title={t('report.result')} actions={<Badge tone="ki">{t('report.aiDraft')}</Badge>} className="lab-report-result">
      <div className="row wrap lab-report-result-actions">
        <span className="small muted num">{scopeLabel(report.scope)} · {formatDateTime(report.createdAt)}</span>
        {readyReport && person.canWrite && <Button icon="note" busy={saving} disabled={busy || successfulTurnCount === savedTurnCount} onClick={() => void save()}>{successfulTurnCount === savedTurnCount ? t('report.saved') : t('report.save')}</Button>}
      </div>
      {reportDifferent && <p className="lab-report-caveat">{t('report.scopeChanged')}</p>}
      {(reportDifferent || coverageDifferent) && <ScopeSummary scope={report.scope} />}
      {report.turns.map((turn, index) => <Answer key={turn.id} turn={turn} initial={index === 0} />)}
      {readyReport && report.threadId && <form className="lab-report-followup" onSubmit={(event) => { event.preventDefault(); void start(false, question) }}>
        <h3>{t('report.followupTitle')}</h3>
        <p className="small muted">{t('report.followupHint')}</p>
        <div className="row wrap lab-report-suggestions">{(['trendQuestion', 'referenceQuestion', 'doctorQuestion'] as const).map((key) => <Button key={key} size="small" disabled={busy} onClick={() => setQuestion(t(`report.${key}`))}>{t(`report.${key}`)}</Button>)}</div>
        <Field label={t('report.yourQuestion')}><Textarea value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={4000} placeholder={t('report.questionPlaceholder')} rows={3} disabled={busy} /></Field>
        <Button type="submit" variant="primary" disabled={!aiReady || busy || !question.trim()}>{t('report.ask')}</Button>
      </form>}
    </Panel>}
    {!report && !busy && <section className="lab-report-outline" aria-label={t('report.outlineTitle')}>
      <h3>{t('report.outlineTitle')}</h3>
      <div className="lab-report-outline-grid">{(['overview', 'changes', 'together', 'questions'] as const).map((key, index) => <div key={key}><span className="lab-report-step">{index + 1}</span><div><strong>{t(`report.outline.${key}.title`)}</strong><p>{t(`report.outline.${key}.hint`)}</p></div></div>)}</div>
    </section>}
    <Panel title={<button type="button" className="text-btn lab-report-toggle" aria-expanded={historyOpen} onClick={() => setHistoryOpen((open) => !open)}><Icon name={historyOpen ? 'chevron-down' : 'chevron-right'} />{t('report.history')}</button>}>
      <SavedReports personId={person.id} open={historyOpen} />
      {!historyOpen && <p className="small muted">{t('report.historyHint')}</p>}
    </Panel>
    <Panel title={<button type="button" className="text-btn lab-report-toggle" aria-expanded={manualOpen} onClick={() => setManualOpen((open) => !open)}><Icon name={manualOpen ? 'chevron-down' : 'chevron-right'} />{t('report.manual')}</button>}>
      {manualOpen ? <Recommendations initialObservationId={initialObservationId} /> : <p className="small muted">{t('report.manualHint')}</p>}
    </Panel>
    <EgressPreviewDialog preview={preview} open={phase === 'preview' && preview !== null} onCancel={cancel} onConfirm={(approved) => {
      const run = runRef.current
      if (run && !run.started) void submit(run, approved)
    }} />
  </div>
}

export default function ReportPage({ initialObservationId, initialManualOpen }: { initialObservationId?: string; initialManualOpen?: boolean }) {
  const { t } = useTranslation('labs')
  const { person } = useActivePerson()
  const [params] = useSearchParams()
  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const range = { from: validDate(params.get('from')), to: validDate(params.get('to')) }
  return <PersonReport key={`${person.id}:${range.from ?? ''}:${range.to ?? ''}:${initialObservationId ?? ''}:${initialManualOpen ?? false}`} person={person} initialRange={range} initialObservationId={initialObservationId} initialManualOpen={initialManualOpen} />
}
