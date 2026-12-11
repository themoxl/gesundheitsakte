/**
 * DICOM viewer (design.md §3, DICOM-Viewer port): compact series list left, `.viewer` in the middle (tool row, stage,
 * slice control), right Info · Markiert · Kommentare · Checkliste · Durchsicht · Befund · KI. Windowing happens in
 * the browser on float32 frames decoded by the server; color series (3D renderings, screenshots) come as true-color
 * PNGs without windowing. Shown slices count as viewed (review progress).
 *
 * Like DICOM-Viewer, the actions sit next to the slice slider where they never scroll away: "Markieren",
 * "Punkt setzen" (click = point, drag = region, then the comment dialog opens), "Kommentar" and "KI fragen"
 * (adds the shown slice to the KI tab).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useParams, useSearchParams } from 'react-router-dom'
import { formatDate } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { EmptyState, Field, LoadingLine, Select, useToast } from '@/core/ui'
import {
  createMark,
  deleteMark,
  getChecklist,
  getProgress,
  getReview,
  getStudy,
  imagingError,
  imagingKeys,
  listComments,
  listMarks,
  type ChecklistQuestion,
  type Comment,
  type Mark,
  type Series,
} from './api'
import { BasketTab, basketKey, EMPTY_DRAFT, MAX_BASKET, openSuggestions, type BasketDraft, type BasketItem } from './BasketTab'
import { ChecklistTab, type ChecklistMode } from './ChecklistTab'
import { CommentDialog, draftFrom, emptyCommentDraft, type CommentDraft } from './CommentDialog'
import { useImagingAreaSlot } from './ImagingAreaNav'
import { CommentsTab, EMPTY_FILTERS, type CommentFilters } from './CommentsTab'
import { MarksTab } from './MarksTab'
import { ProgressTab } from './ProgressTab'
import { markersFor, useProgressTracker } from './review'
import { photometricLabel, SeriesList, seriesShort, seriesTag } from './SeriesList'
import { ToolIcon, type ToolIconName } from './ToolIcon'
import { useViewer, type Tool } from './useViewer'
import { ViewerStage, type StageMarker, type StageShape } from './ViewerStage'
import { InfoTab, ReportTab } from './ViewerTabs'
import { startingSeries } from './windowing'
import './imaging.css'

/** Tool row; "Punkt setzen" (point tool, key M) is a labelled button next to the slider instead. */
const TOOLS: Array<{ id: Tool; icon: ToolIconName; key: string }> = [
  { id: 'stack', icon: 'stack', key: 'b' },
  { id: 'pan', icon: 'hand', key: 'v' },
  { id: 'zoom', icon: 'zoom', key: 'z' },
  { id: 'window', icon: 'window', key: 'f' },
]

const TAB_IDS = ['details', 'notes', 'marks', 'comments', 'checklist', 'review', 'report', 'basket']

/** Ordinary notes stay separate from the viewer's image-linked comments and marks. */
function StudyNotes({ studyId, series, canWrite }: { studyId: string; series: Series | null; canWrite: boolean }) {
  const { t } = useTranslation('imaging')
  const [scope, setScope] = useState<'study' | 'series'>('study')
  const currentSeries = scope === 'series' ? series : null
  const type = currentSeries ? 'imaging_series' : 'imaging_study'
  const id = currentSeries?.id ?? studyId
  return (
    <div className="stack img-tab">
      {series && (
        <Field label={t('notes.scope')}>
          <Select value={scope} onChange={(event) => setScope(event.target.value === 'series' ? 'series' : 'study')} options={[
            { value: 'study', label: t('notes.study') },
            { value: 'series', label: t('notes.series', { label: series.label }) },
          ]} />
        </Field>
      )}
      <p className="muted small">{t('notes.hint')}</p>
      <NotesPanel key={`${type}:${id}`} targetType={type} targetId={id} canWrite={canWrite} />
    </div>
  )
}


function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || typeof el.closest !== 'function') return false
  return Boolean(el.closest('input, textarea, select, [contenteditable="true"], [data-thea], dialog'))
}

export default function ViewerPage() {
  const { t } = useTranslation('imaging')
  const { studyId = '' } = useParams()
  const [params] = useSearchParams()
  const { person, personId } = useActivePerson()
  const notify = useToast()
  const queryClient = useQueryClient()
  const area = useImagingAreaSlot()
  const canWrite = person?.canWrite ?? false

  const study = useQuery({ queryKey: imagingKeys.study(studyId), queryFn: () => getStudy(studyId), enabled: studyId !== '' })
  const seriesList = useMemo(() => study.data?.series ?? [], [study.data])
  const requested = params.get('series')
  const requestedIndex = params.get('index')
  const requestedTab = params.get('tab')
  const requestedComment = params.get('comment')
  const [seriesId, setSeriesId] = useState<string | null>(null)
  const [tab, setTab] = useState(() => (requestedComment ? 'comments' : requestedTab && TAB_IDS.includes(requestedTab) ? requestedTab : 'details'))
  const [shape, setShape] = useState<StageShape | null>(null)
  const [returnTool, setReturnTool] = useState<Tool>('stack')
  const [basket, setBasket] = useState<BasketItem[]>([])
  const [draft, setDraft] = useState<BasketDraft>(EMPTY_DRAFT)
  const [commentDraft, setCommentDraft] = useState<CommentDraft>(() => emptyCommentDraft())
  const [filters, setFilters] = useState<CommentFilters>(() => (requestedComment && !requested ? { ...EMPTY_FILTERS, view: 'all' } : EMPTY_FILTERS))
  const [activeComment, setActiveComment] = useState<string | null>(requestedComment)
  const [commentOpen, setCommentOpen] = useState(false)
  /** the dialog was closed for "Punkt setzen" and comes back after the click */
  const reopenAfterPick = useRef(false)
  const [checklistMode, setChecklistMode] = useState<ChecklistMode>('answer')
  const [checklistDraft, setChecklistDraft] = useState<ChecklistQuestion[] | null>(null)
  const [summaryDraft, setSummaryDraft] = useState<string | null>(null)

  // links from search / Thea while the viewer is open (?tab=…, ?comment=…)
  useEffect(() => {
    if (requestedComment) {
      setActiveComment(requestedComment)
      setTab('comments')
    } else if (requestedTab && TAB_IDS.includes(requestedTab)) setTab(requestedTab)
  }, [requestedComment, requestedTab])

  useEffect(() => {
    if (!seriesList.length) return
    if (seriesId && seriesList.some((s) => s.id === seriesId)) return
    const pick = seriesList.find((s) => s.id === requested) ?? startingSeries(seriesList)
    if (pick) setSeriesId(pick.id)
  }, [seriesList, requested, seriesId])

  const series: Series | null = seriesList.find((s) => s.id === seriesId) ?? null
  const initialIndex = series && series.id === requested && requestedIndex !== null ? Number(requestedIndex) : null
  const viewer = useViewer(series, Number.isFinite(initialIndex) ? initialIndex : null)
  const { frame, loading, error } = viewer.frameState

  // a picked point or region belongs to one slice
  const frameKey = frame ? `${frame.seriesId}:${frame.index}` : ''
  useEffect(() => setShape(null), [frameKey])

  const ownStudy = Boolean(study.data && person && study.data.personId === person.id)
  const marks = useQuery({ queryKey: imagingKeys.marks(studyId), queryFn: () => listMarks(studyId), enabled: ownStudy })
  const comments = useQuery({ queryKey: imagingKeys.comments(studyId), queryFn: () => listComments(studyId), enabled: ownStudy })
  const checklist = useQuery({ queryKey: imagingKeys.checklist(studyId), queryFn: () => getChecklist(studyId), enabled: ownStudy })
  const progress = useQuery({ queryKey: imagingKeys.progress(studyId), queryFn: () => getProgress(studyId), enabled: ownStudy })
  const review = useQuery({ queryKey: imagingKeys.review(studyId), queryFn: () => getReview(studyId), enabled: ownStudy })
  useProgressTracker(studyId, frame, canWrite && ownStudy)

  const commentItems = useMemo(() => comments.data?.items ?? [], [comments.data])
  const markItems = useMemo(() => marks.data?.items ?? [], [marks.data])
  const markers = useMemo(() => markersFor(commentItems, frame), [commentItems, frame])
  const markerNumbers = useMemo(() => new Map(markers.map((m) => [m.id, m.number])), [markers])
  const suggestions = useMemo<StageMarker[]>(
    () =>
      frame
        ? openSuggestions(draft)
            .filter(({ point }) => point.seriesId === frame.seriesId && point.index === frame.index)
            .map(({ point, label }, i) => ({
              id: point.signature,
              number: i + 1,
              label,
              x: point.x,
              y: point.y,
              title: `${t('ki.suggestionPrefix')} ${point.title} – ${point.text}`,
              kind: 'suggestion' as const,
            }))
        : [],
    [draft, frame, t],
  )
  const markCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const mark of markItems) counts.set(mark.seriesId, (counts.get(mark.seriesId) ?? 0) + 1)
    return counts
  }, [markItems])
  const currentMark: Mark | null = series && frame ? (markItems.find((m) => m.seriesId === series.id && m.index === frame.index) ?? null) : null

  const selectTool = useCallback(
    (tool: Tool) => {
      if (tool === 'point' && viewer.tool !== 'point') setReturnTool(viewer.tool)
      viewer.setTool(tool)
    },
    [viewer],
  )

  /** "Punkt setzen": toggles the point tool; an open comment dialog waits until the point is set. */
  const togglePoint = useCallback(() => {
    if (viewer.tool === 'point') {
      viewer.setTool(returnTool)
      if (reopenAfterPick.current) {
        reopenAfterPick.current = false
        setCommentOpen(true)
      }
      return
    }
    selectTool('point')
  }, [viewer, returnTool, selectTool])

  const pick = (value: StageShape) => {
    setShape(value)
    viewer.setTool(returnTool)
    reopenAfterPick.current = false
    // a point belongs to one slice: a series/study draft becomes a comment on this slice
    setCommentDraft((d) => (d.scope === 'slice' || d.scope === 'range' ? d : { ...d, scope: 'slice', fromIndex: frame?.index ?? 0, toIndex: frame?.index ?? 0 }))
    setCommentOpen(true)
  }

  const openNewComment = useCallback(() => {
    setCommentDraft((d) => (d.editingId ? emptyCommentDraft(frame?.index ?? 0) : d))
    setCommentOpen(true)
  }, [frame?.index])

  const editComment = useCallback(
    (comment: Comment) => {
      setActiveComment(comment.id)
      setShape(null)
      setCommentDraft(draftFrom(comment, frame?.index ?? 0))
      setCommentOpen(true)
    },
    [frame?.index],
  )

  const jump = useCallback(
    (target: string, index: number) => {
      viewer.jumpTo(target, index)
      setSeriesId(target)
    },
    [viewer],
  )

  const selectSeries = useCallback((id: string) => setSeriesId(id), [])
  const stepSeries = useCallback(
    (delta: number) => {
      if (!seriesList.length) return
      const position = Math.max(0, seriesList.findIndex((s) => s.id === seriesId))
      const next = seriesList[Math.max(0, Math.min(seriesList.length - 1, position + delta))]
      if (next) setSeriesId(next.id)
    },
    [seriesList, seriesId],
  )

  const invalidateMarks = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.marks(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const toggleMark = useMutation({
    mutationFn: async () => {
      if (!series || !frame) return null
      if (currentMark) {
        await deleteMark(currentMark.id)
        return 'removed' as const
      }
      await createMark(studyId, { seriesId: series.id, index: frame.index, sopUid: frame.sopUid || null, frame: frame.frame })
      return 'added' as const
    },
    onSuccess: async (result) => {
      await invalidateMarks()
      if (result) notify(t(result === 'added' ? 'marks.added' : 'marks.removed', { index: (frame?.index ?? 0) + 1 }))
    },
    onError: (err) => notify(imagingError(err, t), { tone: 'error' }),
  })
  const removeMark = useMutation({
    mutationFn: (mark: Mark) => deleteMark(mark.id),
    onSuccess: invalidateMarks,
    onError: (err) => notify(imagingError(err, t), { tone: 'error' }),
  })

  const openComment = openNewComment

  const addToBasket = useCallback((quiet = false) => {
    if (!series || !frame) return
    const item: BasketItem = {
      seriesId: series.id,
      seriesLabel: series.label,
      index: frame.index,
      count: series.frameCount,
      center: frame.color ? null : viewer.window.center,
      width: frame.color ? null : viewer.window.width,
      color: frame.color,
    }
    setBasket((current) => {
      if (current.length >= MAX_BASKET) {
        notify(t('basket.full', { max: MAX_BASKET }), { tone: 'info' })
        return current
      }
      if (current.some((c) => basketKey(c) === basketKey(item))) {
        if (!quiet) notify(t('basket.duplicate'), { tone: 'info' })
        return current
      }
      if (!quiet) notify(t('basket.added', { index: item.index + 1 }))
      return [...current, item]
    })
  }, [series, frame, viewer.window.center, viewer.window.width, notify, t])

  /** "KI fragen": the shown slice into the KI tab (if not there yet), then the question field. */
  const askAi = useCallback(() => {
    addToBasket(true)
    setTab('basket')
    window.setTimeout(() => document.querySelector<HTMLTextAreaElement>('.img-ki textarea')?.focus(), 0)
  }, [addToBasket])

  // keyboard shortcuts (DICOM-Viewer), never while typing or inside Thea
  const keyState = useRef({ viewer, selectTool, canWrite, stepSeries, toggle: () => toggleMark.mutate(), openComment, togglePoint })
  keyState.current = { viewer, selectTool, canWrite, stepSeries, toggle: () => toggleMark.mutate(), openComment, togglePoint }
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const { viewer, selectTool, canWrite, stepSeries, toggle, openComment, togglePoint } = keyState.current
      if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey) return
      if (isTypingTarget(event.target) || document.querySelector('dialog[open]')) return
      if (event.key === 'Escape') {
        if (viewer.tool === 'point') {
          togglePoint()
          event.preventDefault()
        }
        return
      }
      if (event.shiftKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
        event.preventDefault()
        stepSeries(event.key === 'ArrowUp' ? -1 : 1)
        return
      }
      const actions: Record<string, () => void> = {
        ArrowUp: () => viewer.step(-1),
        ArrowLeft: () => viewer.step(-1),
        ArrowDown: () => viewer.step(1),
        ArrowRight: () => viewer.step(1),
        PageUp: () => viewer.step(-10),
        PageDown: () => viewer.step(10),
        Home: () => viewer.goTo(0),
        End: () => viewer.goTo(viewer.count - 1),
        r: viewer.reset,
        '+': () => viewer.setZoom(viewer.zoom * 1.25),
        '=': () => viewer.setZoom(viewer.zoom * 1.25),
        '-': () => viewer.setZoom(viewer.zoom / 1.25),
      }
      for (const tool of TOOLS) {
        if (tool.id === 'window' && viewer.color) continue // color series: nothing to window
        actions[tool.key] = () => selectTool(tool.id)
      }
      if (canWrite) {
        actions.x = toggle
        actions.c = openComment
        actions.m = togglePoint
      }
      const action = actions[event.key]
      if (action) {
        event.preventDefault()
        action()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  // another study: empty basket and drafts
  useEffect(() => {
    setBasket([])
    setDraft(EMPTY_DRAFT)
    setCommentDraft(emptyCommentDraft())
    setChecklistDraft(null)
    setChecklistMode('answer')
    setSummaryDraft(null)
    setCommentOpen(false)
    reopenAfterPick.current = false
  }, [studyId])

  const studyLabel = study.data?.label ?? t('nav.title')
  useTheaContext({
    module: 'imaging',
    screen: 'viewer',
    personId,
    entities: [
      ...(study.data ? [{ type: 'imaging_study', id: study.data.id, label: study.data.label }] : []),
      ...(series ? [{ type: 'imaging_series', id: series.id, label: series.label }] : []),
    ],
    selection: series ? { type: 'imaging_series', id: series.id, label: series.label } : null,
    viewText: [t('nav.title'), studyLabel, series?.label].filter(Boolean).join(' › '),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  if (study.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (study.isError || !study.data) {
    return (
      <Page title={t('nav.title')}>
        <EmptyState error icon="scan" title={t('viewer.loadError')} text={imagingError(study.error, t)} />
      </Page>
    )
  }
  if (study.data.personId !== person.id) {
    return (
      <Page title={t('nav.title')}>
        <EmptyState icon="scan" title={t('viewer.otherPerson')} />
      </Page>
    )
  }

  const data = study.data
  const presetOption = viewer.presets.find((p) => p.id === viewer.presetId)
  const presetLabel = viewer.color
    ? ''
    : presetOption
      ? (presetOption.label ?? t(presetOption.labelKey ?? 'presets.custom'))
      : t('presets.custom')
  const colorLabel = series ? photometricLabel(series, t) : ''
  const seriesMeta = series
    ? [seriesTag(series, t), series.modality, series.orientation ? t(`orientation.${series.orientation}`) : ''].filter(Boolean).join(' · ')
    : ''
  const inBasket = series && frame ? basket.some((b) => b.seriesId === series.id && b.index === frame.index) : false
  const checklistItems = checklist.data?.items ?? []
  const answered = checklistItems.filter((i) => i.answer !== 'open').length
  const statusById = new Map((progress.data?.series ?? []).map((s) => [s.seriesId, s.status]))
  const markLabel = currentMark ? t('marks.unmark') : t('marks.mark')
  const count = (value: number | string) => <span className="count">{value}</span>

  return (
    <Page
      title={data.label}
      fill
      breadcrumb={
        <span>
          {t('nav.title')} › {data.studyDate ? formatDate(data.studyDate) : t('viewer.noDate')}
        </span>
      }
    >
      {area
        ? createPortal(
            <SeriesList
              study={data}
              selectedId={series?.id ?? null}
              onSelect={(id) => {
                selectSeries(id)
                area.onNavigate() // phone: close the drawer
              }}
              progress={progress.data ?? null}
              markCounts={markCounts}
            />,
            area.element,
          )
        : null}
      <div className="viewer img-viewer">
        <div className="tool-row img-tools" role="toolbar" aria-label={t('tools.label')}>
          <AreaNavButton>{t('series.title')}</AreaNavButton>
          <label className="img-series-switch">
            <span className="sr-only">{t('series.switch')}</span>
            <select
              className="input"
              aria-label={t('series.switch')}
              title={t('series.switchHint')}
              value={series?.id ?? ''}
              onChange={(e) => selectSeries(e.target.value)}
              disabled={seriesList.length < 2}
            >
              {seriesList.map((s) => (
                <option key={s.id} value={s.id}>
                  {seriesShort(s, t)} ({s.frameCount}){statusById.get(s.id) === 'complete' ? ' ✓' : statusById.get(s.id) === 'viewed' ? ' ◐' : ''}
                </option>
              ))}
            </select>
          </label>
          <span className="img-sep" aria-hidden="true" />
          {TOOLS.map((tool) => {
            const noWindow = tool.id === 'window' && viewer.color
            return (
              <button
                key={tool.id}
                type="button"
                className="icon-btn"
                aria-pressed={viewer.tool === tool.id}
                aria-label={`${t(`tools.${tool.id}`)} (${tool.key.toUpperCase()})`}
                title={noWindow ? t('color.windowTool') : `${t(`tools.${tool.id}`)} (${tool.key.toUpperCase()})`}
                onClick={() => selectTool(tool.id)}
                disabled={noWindow}
              >
                <ToolIcon name={tool.icon} />
              </button>
            )
          })}
          <span className="img-sep" aria-hidden="true" />
          <button
            type="button"
            className="icon-btn"
            aria-label={t('tools.zoomOut')}
            title={t('tools.zoomOut')}
            disabled={!frame || viewer.zoom <= 0.125}
            onClick={() => viewer.setZoom(viewer.zoom / 1.25)}
          >
            <ToolIcon name="minus" />
          </button>
          <span className="img-zoom-value tiny">{Math.round(viewer.zoom * 100)} %</span>
          <button
            type="button"
            className="icon-btn"
            aria-label={t('tools.zoomIn')}
            title={t('tools.zoomIn')}
            disabled={!frame || viewer.zoom >= 8}
            onClick={() => viewer.setZoom(viewer.zoom * 1.25)}
          >
            <ToolIcon name="plus" />
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label={`${t('tools.reset')} (R)`}
            title={`${t('tools.reset')} (R)`}
            disabled={!frame}
            onClick={viewer.reset}
          >
            <ToolIcon name="reset" />
          </button>
          <span className="img-sep" aria-hidden="true" />
          {viewer.color ? (
            <span className="img-color-hint tiny" title={t('color.noWindowingHint')} data-testid="color-hint">
              {t('color.noWindowing')}
            </span>
          ) : (
            <label className="img-preset">
              <span className="sr-only">{t('tools.preset')}</span>
              <select
                className="input"
                aria-label={t('tools.preset')}
                value={viewer.presetId}
                onChange={(e) => viewer.applyPreset(e.target.value)}
                disabled={!frame}
              >
                {viewer.presetId === 'custom' ? <option value="custom">{t('presets.custom')}</option> : null}
                {viewer.presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label ?? t(p.labelKey ?? 'presets.custom')}
                    {p.kind === 'dicom' || p.kind === 'ct' ? ` (${p.width} / ${p.center})` : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <ViewerStage
          frame={frame}
          loading={loading}
          error={error}
          window={viewer.window}
          zoom={viewer.zoom}
          pan={viewer.pan}
          tool={viewer.tool}
          index={viewer.index}
          count={viewer.count}
          seriesLabel={series?.label ?? ''}
          seriesMeta={seriesMeta}
          presetLabel={presetLabel}
          colorLabel={colorLabel}
          markers={markers}
          suggestions={suggestions}
          draft={shape}
          marked={currentMark !== null}
          activeMarker={activeComment}
          emptyText={t('viewer.noImages')}
          onGoTo={viewer.goTo}
          onStep={viewer.step}
          onZoom={viewer.setZoom}
          onPan={viewer.setPan}
          onWindow={viewer.setManualWindow}
          onPick={pick}
          onMarker={(id) => {
            setActiveComment(id)
            setFilters((f) => ({ ...f, view: 'here' }))
            setTab('comments')
          }}
          onSuggestion={() => setTab('basket')}
          onCancelPoint={togglePoint}
        />
        <div className="slice-control img-slices">
          <button
            type="button"
            className="icon-btn"
            aria-label={t('slices.previous')}
            title={t('slices.previous')}
            disabled={viewer.index <= 0}
            onClick={() => viewer.step(-1)}
          >
            <ToolIcon name="left" />
          </button>
          <input
            type="range"
            min={1}
            max={Math.max(viewer.count, 1)}
            value={viewer.index + 1}
            disabled={viewer.count < 2}
            aria-label={t('slices.slider')}
            onChange={(e) => viewer.goTo(Number(e.target.value) - 1)}
          />
          <button
            type="button"
            className="icon-btn"
            aria-label={t('slices.next')}
            title={t('slices.next')}
            disabled={viewer.index >= viewer.count - 1}
            onClick={() => viewer.step(1)}
          >
            <ToolIcon name="right" />
          </button>
          <span className="img-slice-number num" aria-live="polite" data-testid="slice-number">
            {viewer.count ? `${viewer.index + 1} / ${viewer.count}` : '– / –'}
          </span>
          <span className="img-sep" aria-hidden="true" />
          <div className="img-actions" role="group" aria-label={t('actions.label')}>
            {canWrite ? (
              <>
                <button
                  type="button"
                  className="btn small img-mark-btn"
                  aria-pressed={currentMark !== null}
                  aria-label={`${markLabel} (X)`}
                  title={`${markLabel} (X)`}
                  disabled={!frame || toggleMark.isPending}
                  onClick={() => toggleMark.mutate()}
                >
                  <ToolIcon name={currentMark ? 'starFilled' : 'star'} />
                  <span className="img-btn-label">{currentMark ? t('marks.marked') : t('marks.markShort')}</span>
                </button>
                <button
                  type="button"
                  className="btn small primary img-point-btn"
                  aria-pressed={viewer.tool === 'point'}
                  aria-label={`${t('points.set')} (M)`}
                  title={t('points.setHint')}
                  disabled={!frame}
                  onClick={togglePoint}
                >
                  <ToolIcon name="crosshair" />
                  <span className="img-point-label">{viewer.tool === 'point' ? t('points.placing') : t('points.set')}</span>
                </button>
                <button
                  type="button"
                  className="btn small img-comment-btn"
                  aria-label={`${t('comments.addShort')} (C)`}
                  title={`${t('comments.addHint')} (C)`}
                  onClick={openComment}
                >
                  <ToolIcon name="comment" />
                  <span className="img-btn-label">{t('comments.addShort')}</span>
                </button>
              </>
            ) : null}
            <button
              type="button"
              className="btn small img-ki-btn"
              onClick={askAi}
              disabled={!frame || (!inBasket && basket.length >= MAX_BASKET)}
              title={t('ki.askHint', { max: MAX_BASKET })}
              aria-label={t('ki.ask')}
            >
              <ToolIcon name="sparkle" />
              <span className="img-ki-label">{t('ki.ask')}</span>
              {basket.length ? <span className="count">{basket.length}</span> : null}
            </button>
          </div>
        </div>
      </div>
      <ContextPanel
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', label: t('tabs.info'), content: <InfoTab study={data} series={series} index={viewer.index} /> },
          { id: 'notes', content: <StudyNotes key={data.id} studyId={data.id} series={series} canWrite={canWrite && ownStudy} /> },
          {
            id: 'marks',
            label: (
              <>
                {t('tabs.marks')}
                {markItems.length ? count(markItems.length) : null}
              </>
            ),
            content: (
              <MarksTab
                marks={markItems}
                loading={marks.isPending}
                current={series && frame ? { seriesId: series.id, index: frame.index, count: series.frameCount, label: series.label } : null}
                isMarked={currentMark !== null}
                canWrite={canWrite}
                onToggle={() => toggleMark.mutate()}
                onJump={jump}
                onRemove={(mark) => removeMark.mutate(mark)}
              />
            ),
          },
          {
            id: 'comments',
            label: (
              <>
                {t('tabs.comments')}
                {commentItems.length ? count(commentItems.length) : null}
              </>
            ),
            content: (
              <CommentsTab
                studyId={data.id}
                seriesList={seriesList}
                series={series}
                frame={frame}
                comments={commentItems}
                loading={comments.isPending}
                canWrite={canWrite}
                pointMode={viewer.tool === 'point'}
                markerNumbers={markerNumbers}
                filters={filters}
                onFilters={(patch) => setFilters((f) => ({ ...f, ...patch }))}
                activeId={activeComment}
                onActive={setActiveComment}
                onPoint={togglePoint}
                onNew={openNewComment}
                onEdit={editComment}
                onJump={(target, index, commentId) => {
                  setActiveComment(commentId)
                  jump(target, index)
                }}
              />
            ),
          },
          {
            id: 'checklist',
            label: (
              <>
                {t('tabs.checklist')}
                {checklistItems.length ? count(`${answered}/${checklistItems.length}`) : null}
              </>
            ),
            content: (
              <ChecklistTab
                studyId={data.id}
                personId={personId}
                canWrite={canWrite}
                items={checklistItems}
                loading={checklist.isPending}
                mode={checklistMode}
                onMode={setChecklistMode}
                draft={checklistDraft}
                onDraft={setChecklistDraft}
              />
            ),
          },
          {
            id: 'review',
            label: (
              <>
                {t('tabs.review')}
                {progress.data ? count(`${progress.data.seriesViewed}/${progress.data.seriesTotal}`) : null}
              </>
            ),
            content: (
              <ProgressTab
                study={data}
                progress={progress.data}
                review={review.data}
                loading={progress.isPending}
                canWrite={canWrite}
                onSelectSeries={selectSeries}
              />
            ),
          },
          {
            id: 'report',
            label: t('tabs.report'),
            content: (
              <ReportTab
                study={data}
                personId={personId}
                canWrite={canWrite}
                review={review.data}
                summaryDraft={summaryDraft}
                onSummaryDraft={setSummaryDraft}
              />
            ),
          },
          {
            id: 'basket',
            label: (
              <>
                {t('tabs.ki')}
                {basket.length ? count(basket.length) : null}
              </>
            ),
            content: (
              <BasketTab
                studyId={data.id}
                personId={personId}
                items={basket}
                current={{ inBasket, full: basket.length >= MAX_BASKET, available: frame !== null }}
                canWrite={canWrite}
                onAddCurrent={() => addToBasket()}
                onRemove={(key) => setBasket((current) => current.filter((b) => basketKey(b) !== key))}
                onClear={() => setBasket([])}
                onJump={jump}
                draft={draft}
                onDraft={(patch) => setDraft((d) => ({ ...d, ...patch }))}
                seriesLabel={(id) => {
                  const s = seriesList.find((x) => x.id === id)
                  return s ? seriesShort(s, t) : ''
                }}
              />
            ),
          },
        ]}
      />
      {canWrite ? (
        <CommentDialog
          open={commentOpen}
          onClose={() => setCommentOpen(false)}
          studyId={data.id}
          personId={personId}
          series={series}
          frame={frame}
          comments={commentItems}
          shape={shape}
          draft={commentDraft}
          onDraft={(patch) => setCommentDraft((d) => (patch === null ? emptyCommentDraft(frame?.index ?? 0) : { ...d, ...patch }))}
          onPickShape={() => {
            reopenAfterPick.current = true
            setCommentOpen(false)
            selectTool('point')
          }}
          onClearShape={() => setShape(null)}
          onSaved={(comment) => {
            setCommentOpen(false)
            setActiveComment(comment.id)
            setFilters((f) => ({ ...f, view: 'here' }))
            setTab('comments')
          }}
        />
      ) : null}
    </Page>
  )
}
