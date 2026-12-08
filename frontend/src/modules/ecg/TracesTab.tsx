/**
 * "Kurven": all traces of the exam (CSV, reconstructed from scans, vector PDF, smartwatch) on ECG paper with zoom,
 * beat markers (signal analysis) and comment ranges. Reconstructed and vector traces show "Original |
 * Rekonstruiert": the crop of the original page above (or next to) the curve, with synchronized horizontal zoom and
 * scrolling. A drag selects a time window for a comment or the AI selection.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatDateTime, formatNumber } from '@/core/format'
import { Badge, Button, Checkbox, Dialog, EmptyState, Field, Input, LoadingLine, Select, useToast, type Tone } from '@/core/ui'
import { uploadWaveform, type EcgExam } from './api'
import { clampWindow, DEFAULT_ZOOM, formatSeconds, msToMm, ZOOM_STEPS } from './paper'
import {
  deleteTrace,
  getAnalysis,
  getTraceData,
  importSmartwatch,
  MAX_WINDOW_MS,
  studioKeys,
  traceOriginalUrl,
  updateTrace,
  type Comment,
  type Trace,
  type TraceSource,
} from './studio'
import { traceDuration, TraceView, type RangeMark, type TimeRange } from './TraceView'

export const sourceTone = (source: TraceSource): Tone => (source === 'digitized' ? 'info' : 'neutral')

export interface TraceTarget {
  trace: Trace
  lead: string | null
  range: TimeRange | null
}

function SourceBadge({ trace }: { trace: Trace }) {
  const { t } = useTranslation('ecg')
  return <Badge tone={sourceTone(trace.source)}>{t(`source.${trace.source}`)}</Badge>
}

/** Original crop and reconstruction, time-aligned; one scroll position, one zoom. */
function SideBySide({ trace, children, width, layout }: { trace: Trace; children: ReactNode; width: number; layout: 'stacked' | 'columns' }) {
  const { t } = useTranslation('ecg')
  const left = useRef<HTMLDivElement>(null)
  const right = useRef<HTMLDivElement>(null)
  const syncing = useRef(false)
  const sync = (from: HTMLDivElement | null, to: HTMLDivElement | null) => {
    if (!from || !to || syncing.current) return
    syncing.current = true
    to.scrollLeft = from.scrollLeft
    requestAnimationFrame(() => {
      syncing.current = false
    })
  }
  const original = (
    <figure className="ecg-figure">
      <figcaption className="eyebrow">{t('sideBySide.original')}</figcaption>
      <img className="ecg-original" src={traceOriginalUrl(trace.id)} alt={t('sideBySide.original')} style={{ width }} />
    </figure>
  )
  const reconstructed = (
    <figure className="ecg-figure">
      <figcaption className="eyebrow">{t(trace.reconstructed ? 'sideBySide.reconstructed' : 'sideBySide.vector')}</figcaption>
      {children}
    </figure>
  )
  if (layout === 'stacked') {
    return (
      <div className="ecg-scroll" data-testid="ecg-sbs">
        <div className="ecg-stack" style={{ width }}>
          {original}
          {reconstructed}
        </div>
      </div>
    )
  }
  return (
    <div className="ecg-columns" data-testid="ecg-sbs">
      <div className="ecg-scroll" ref={left} onScroll={() => sync(left.current, right.current)}>
        <div style={{ width }}>{original}</div>
      </div>
      <div className="ecg-scroll" ref={right} onScroll={() => sync(right.current, left.current)}>
        <div style={{ width }}>{reconstructed}</div>
      </div>
    </div>
  )
}

function Provenance({ trace }: { trace: Trace }) {
  const { t } = useTranslation('ecg')
  const params = trace.params as Record<string, unknown>
  const grid = params.grid as { pxPerMmX?: number; method?: string } | undefined
  const warnings = (params.warnings as string[] | undefined) ?? []
  const calibration = ((params.calibration as Array<{ heightMm: number } | null> | undefined) ?? []).find(Boolean)
  const meta = trace.sourceMeta as Record<string, string | undefined>
  const rows: Array<[string, string]> = []
  if (trace.source === 'smartwatch') {
    if (meta.device) rows.push([t('provenance.device'), meta.device])
    if (meta.recorded_at) rows.push([t('provenance.recordedAt'), meta.recorded_at])
    if (meta.sample_rate) rows.push([t('provenance.sampleRate'), meta.sample_rate])
    if (meta.software_version) rows.push([t('provenance.software'), meta.software_version])
    if (meta.symptoms) rows.push([t('provenance.symptoms'), meta.symptoms])
  }
  if (trace.algorithm) rows.push([t('provenance.algorithm'), trace.algorithm])
  if (trace.pageNo) rows.push([t('provenance.page'), String(trace.pageNo)])
  if (params.paperSpeedMmS) rows.push([t('reconstruct.speed'), `${formatNumber(params.paperSpeedMmS as number)} mm/s`])
  const gains = (params.gainMmMv as number[] | undefined) ?? []
  if (gains.length) rows.push([t('reconstruct.gain'), `${gains.map((g) => formatNumber(g, 1)).join(' / ')} mm/mV`])
  if (calibration) rows.push([t('provenance.calibration'), t('provenance.calibrationFound', { height: formatNumber(calibration.heightMm, 1) })])
  if (grid?.pxPerMmX) rows.push([t('provenance.grid'), `${formatNumber(grid.pxPerMmX, 2)} px/mm (${t(`provenance.gridMethod.${grid.method ?? 'detected'}`)})`])
  if (trace.quality !== null && trace.quality !== undefined) rows.push([t('provenance.quality'), `${formatNumber(Math.round(trace.quality * 100))} %`])
  if (meta.filename) rows.push([t('provenance.file'), meta.filename])
  rows.push([t('provenance.created'), formatDateTime(trace.createdAt)])
  return (
    <details className="ecg-provenance">
      <summary>{t('provenance.title')}</summary>
      {trace.source === 'smartwatch' && meta.classification ? (
        <p className="small">
          <strong>{t('provenance.classification')}:</strong> „{meta.classification}“ <span className="muted">({t('provenance.classificationHint')})</span>
        </p>
      ) : null}
      <dl className="kv ecg-kv">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {warnings.length ? (
        <ul className="ecg-warnings small">
          {warnings.map((code) => (
            <li key={code}>{t(`reconstruct.warnings.${code}`, { defaultValue: code })}</li>
          ))}
        </ul>
      ) : null}
    </details>
  )
}

export function TracesTab({
  exam,
  traces,
  loading,
  comments,
  canWrite,
  selectedId,
  onSelectTrace,
  focusComment,
  onComment,
  onBasket,
  basketFull,
}: {
  exam: EcgExam
  traces: Trace[]
  loading: boolean
  comments: Comment[]
  canWrite: boolean
  selectedId: string | null
  onSelectTrace: (id: string) => void
  focusComment: string | null
  onComment: (target: TraceTarget) => void
  onBasket: (target: TraceTarget & { range: TimeRange }) => void
  basketFull: boolean
}) {
  const { t, i18n } = useTranslation('ecg')
  const client = useQueryClient()
  const toast = useToast()
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const trace = traces.find((tr) => tr.id === selectedId) ?? traces[0] ?? null
  const [zoom, setZoom] = useState<number>(DEFAULT_ZOOM)
  const [layout, setLayout] = useState<'stacked' | 'columns'>('stacked')
  const [showBeats, setShowBeats] = useState(true)
  const [lead, setLead] = useState('')
  const [selection, setSelection] = useState<TimeRange | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const watchPicker = useRef<HTMLInputElement>(null)
  const csvPicker = useRef<HTMLInputElement>(null)
  const data = useQuery({ queryKey: studioKeys.data(trace?.id ?? ''), queryFn: () => getTraceData(trace!.id), enabled: !!trace })
  const analysis = useQuery({ queryKey: studioKeys.analysis(trace?.id ?? ''), queryFn: () => getAnalysis(trace!.id), enabled: !!trace && showBeats })
  useEffect(() => {
    setSelection(null)
    setLead('')
  }, [trace?.id])
  const focused = comments.find((c) => c.id === focusComment && c.traceId === trace?.id)
  useEffect(() => {
    if (focused && focused.fromMs !== null && focused.fromMs !== undefined) setSelection({ fromMs: focused.fromMs, toMs: focused.toMs ?? focused.fromMs })
  }, [focused])
  const invalidate = () => Promise.all([['ecg'], ['thea'], ['timeline']].map((queryKey) => client.invalidateQueries({ queryKey })))
  const importWatch = useMutation({
    mutationFn: (file: File) => importSmartwatch(exam.id, file),
    onSuccess: async (created) => {
      await invalidate()
      onSelectTrace(created.id)
      toast(t('traces.imported'))
    },
  })
  const importCsv = useMutation({
    mutationFn: (file: File) => uploadWaveform(exam.id, file),
    onSuccess: async () => {
      await invalidate()
      toast(t('traces.imported'))
    },
  })
  const rename = useMutation({
    mutationFn: (label: string) => updateTrace(trace!.id, { label }),
    onSuccess: async () => {
      setRenaming(null)
      await invalidate()
    },
  })
  const remove = useMutation({
    mutationFn: () => deleteTrace(trace!.id),
    onSuccess: async () => {
      setConfirmDelete(false)
      await invalidate()
      toast(t('common:state.deleted'))
    },
  })
  const marks: RangeMark[] = useMemo(
    () =>
      comments
        .filter((c) => c.traceId === trace?.id && c.fromMs !== null && c.fromMs !== undefined)
        .map((c) => ({ id: c.id, fromMs: c.fromMs!, toMs: c.toMs ?? c.fromMs!, lead: c.lead ?? null, level: c.level })),
    [comments, trace?.id],
  )
  const beats = useMemo(() => {
    if (!showBeats || !analysis.data) return null
    const primary = analysis.data.leads.find((l) => l.lead === (trace?.leads[0] ?? '')) ?? analysis.data.leads[0]
    return primary?.rPeaksMs ?? null
  }, [analysis.data, showBeats, trace?.leads])

  const imports = canWrite ? (
    <div className="row wrap ecg-imports">
      <Button icon="upload" busy={importWatch.isPending} onClick={() => watchPicker.current?.click()}>
        {t('traces.importWatch')}
      </Button>
      <input ref={watchPicker} type="file" accept=".csv,text/csv" hidden data-testid="ecg-watch-file" onChange={(e) => { const file = e.target.files?.[0]; if (file) importWatch.mutate(file); e.target.value = '' }} />
      {exam.waveformSampleCount === 0 ? (
        <>
          <Button icon="upload" variant="ghost" busy={importCsv.isPending} onClick={() => csvPicker.current?.click()}>
            {t('trace.upload')}
          </Button>
          <input ref={csvPicker} type="file" accept=".csv,text/csv" hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) importCsv.mutate(file); e.target.value = '' }} />
        </>
      ) : null}
      <span className="muted small">{t('traces.importHint')}</span>
      {importWatch.error || importCsv.error ? (
        <p className="field-error" role="alert">
          {errorMessage(importWatch.error ?? importCsv.error, t, 'ecg')}
        </p>
      ) : null}
    </div>
  ) : null

  if (loading) return <LoadingLine label={t('common:state.loading')} />
  if (!trace) {
    return (
      <div className="stack">
        <EmptyState compact icon="activity" title={t('traces.empty')} text={t('traces.emptyHint')} />
        {imports}
      </div>
    )
  }
  const duration = trace.durationMs
  const hasOriginal = !!trace.documentId && !!trace.crop && (trace.source === 'digitized' || trace.source === 'pdf_vector')
  const width = Math.round(msToMm(data.data ? traceDuration(data.data) : duration) * zoom)
  const zoomIndex = ZOOM_STEPS.indexOf(zoom as (typeof ZOOM_STEPS)[number])
  const target = (): TraceTarget => ({ trace, lead: lead || null, range: selection })
  const basketRange = selection && selection.toMs > selection.fromMs ? clampWindow(selection.fromMs, selection.toMs, duration, MAX_WINDOW_MS) : clampWindow(selection?.fromMs ?? 0, (selection?.fromMs ?? 0) + 10000, duration, MAX_WINDOW_MS)
  const viewer = data.data ? (
    <TraceView data={data.data} label={trace.label} zoom={zoom} beats={beats} marks={marks} activeMark={focusComment} selection={selection} onSelect={setSelection} />
  ) : null

  return (
    <div className="stack ecg-traces">
      <ul className="ecg-trace-list" aria-label={t('traces.list')}>
        {traces.map((tr) => (
          <li key={tr.id}>
            <button type="button" className="ecg-trace-item" aria-pressed={tr.id === trace.id} onClick={() => onSelectTrace(tr.id)}>
              <strong>{tr.label}</strong>
              <span className="row wrap">
                <SourceBadge trace={tr} />
                <span className="muted tiny">
                  {tr.leads.join(', ')} · {formatSeconds(tr.durationMs, locale)}
                  {tr.analysisSummary?.beats ? ` · ${t('reconstruct.beats', { count: tr.analysisSummary.beats })}` : ''}
                  {tr.commentCount ? ` · ${t('traces.comments', { count: tr.commentCount })}` : ''}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <section className="stack ecg-viewer" aria-label={trace.label}>
        <div className="row wrap ecg-viewer-head">
          <h3>{trace.label}</h3>
          <SourceBadge trace={trace} />
          <span className="spacer" />
          {canWrite ? (
            <>
              <Button size="small" variant="ghost" icon="pencil" onClick={() => setRenaming(trace.label)}>
                {t('traces.rename')}
              </Button>
              <Button size="small" variant="ghost" icon="trash" onClick={() => setConfirmDelete(true)}>
                {t('common:actions.delete')}
              </Button>
            </>
          ) : null}
        </div>
        {trace.reconstructed ? (
          <div className="note-strip info">
            <p>{t('reconstruct.label')}</p>
          </div>
        ) : null}
        <div className="toolbar ecg-toolbar">
          <div className="row ecg-zoom" role="group" aria-label={t('traces.zoom')}>
            <Button size="small" variant="ghost" aria-label={t('traces.zoomOut')} title={t('traces.zoomOut')} disabled={zoomIndex <= 0} onClick={() => setZoom(ZOOM_STEPS[Math.max(0, zoomIndex - 1)])}>
              −
            </Button>
            <span className="tiny muted" data-testid="ecg-zoom">{t('traces.zoomValue', { value: formatNumber(zoom) })}</span>
            <Button size="small" variant="ghost" aria-label={t('traces.zoomIn')} title={t('traces.zoomIn')} disabled={zoomIndex >= ZOOM_STEPS.length - 1} onClick={() => setZoom(ZOOM_STEPS[Math.min(ZOOM_STEPS.length - 1, zoomIndex + 1)])}>
              +
            </Button>
          </div>
          {hasOriginal ? (
            <div className="seg" role="group" aria-label={t('sideBySide.layout')}>
              <button type="button" aria-pressed={layout === 'stacked'} onClick={() => setLayout('stacked')}>
                {t('sideBySide.stacked')}
              </button>
              <button type="button" aria-pressed={layout === 'columns'} onClick={() => setLayout('columns')}>
                {t('sideBySide.columns')}
              </button>
            </div>
          ) : null}
          <Checkbox label={t('traces.beats')} checked={showBeats} onChange={(e) => setShowBeats(e.target.checked)} />
          <span className="spacer" />
          <Select aria-label={t('trace.lead')} value={lead} onChange={(e) => setLead(e.target.value)} options={[{ value: '', label: t('traces.allLeads') }, ...trace.leads.map((value) => ({ value, label: `${t('trace.lead')} ${value}` }))]} />
        </div>
        {data.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
        {data.isError ? <p className="field-error">{errorMessage(data.error, t, 'ecg')}</p> : null}
        {viewer ? (hasOriginal ? <SideBySide trace={trace} width={width} layout={layout}>{viewer}</SideBySide> : <div className="ecg-scroll">{viewer}</div>) : null}
        <p className="muted tiny">{t('traces.paperHint')}</p>
        <div className="row wrap ecg-selection-bar" aria-live="polite">
          <span className="small">
            {selection
              ? selection.toMs > selection.fromMs
                ? t('traces.selectionRange', { from: formatSeconds(selection.fromMs, locale), to: formatSeconds(selection.toMs, locale) })
                : t('traces.selectionPoint', { at: formatSeconds(selection.fromMs, locale) })
              : t('traces.noSelection')}
          </span>
          {canWrite ? (
            <Button size="small" icon="note" onClick={() => onComment(target())}>
              {selection ? t('traces.commentSelection') : t('traces.commentTrace')}
            </Button>
          ) : null}
          <Button size="small" icon="sparkle" disabled={basketFull} onClick={() => onBasket({ ...target(), range: { fromMs: basketRange.fromMs, toMs: basketRange.toMs } })}>
            {t('basket.add')}
          </Button>
          {selection ? (
            <Button size="small" variant="ghost" onClick={() => setSelection(null)}>
              {t('original.clear')}
            </Button>
          ) : null}
          {trace.source === 'csv' && exam.waveformSampleCount > 0 ? (
            <a href={`/api/v1/ecg/${exam.id}/waveform/file`} download className="small">
              {t('trace.download')}
            </a>
          ) : null}
        </div>
        <Provenance trace={trace} />
      </section>
      {imports}
      <Dialog
        open={renaming !== null}
        title={t('traces.rename')}
        onClose={() => setRenaming(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRenaming(null)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="primary" busy={rename.isPending} disabled={!renaming?.trim()} onClick={() => renaming && rename.mutate(renaming.trim())}>
              {t('common:actions.save')}
            </Button>
          </>
        }
      >
        <Field label={t('reconstruct.name')}>
          <Input value={renaming ?? ''} maxLength={200} onChange={(e) => setRenaming(e.target.value)} />
        </Field>
      </Dialog>
      <Dialog
        open={confirmDelete}
        title={t('traces.deleteTitle')}
        onClose={() => setConfirmDelete(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t(trace.source === 'csv' ? 'traces.deleteCsv' : 'traces.deleteText')}</p>
        {remove.error ? <p className="field-error">{errorMessage(remove.error, t, 'ecg')}</p> : null}
      </Dialog>
    </div>
  )
}
