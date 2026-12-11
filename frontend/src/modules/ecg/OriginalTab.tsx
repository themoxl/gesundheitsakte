/**
 * "Original": pages of the linked reports (scan, photo, PDF page) with a drawing layer. Drag = region, click = point.
 * A region can be translated into a curve ("Übersetzen"), read as vector curve (PDF), commented or added to the
 * AI selection; a point can be commented. Existing page comments and reconstruction regions are drawn on the page.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Badge, Button, EmptyState, LoadingLine, Select } from '@/core/ui'
import { listSources, pageImageUrl, studioKeys, type Comment, type Rect, type Shape, type SourceDoc, type Trace } from './studio'

export interface PageSelection {
  documentId: string
  pageNo: number
  shape: Shape
}

const vars = (shape: { x: number; y: number; w?: number | null; h?: number | null }) =>
  ({ '--x': shape.x, '--y': shape.y, '--w': shape.w ?? 0, '--h': shape.h ?? 0 }) as CSSProperties

export function OriginalTab({
  examId,
  canWrite,
  comments,
  traces,
  focusComment,
  onDigitize,
  onVector,
  onComment,
  onBasket,
  onOpenTrace,
  onOpenComment,
  basketFull,
}: {
  examId: string
  canWrite: boolean
  comments: Comment[]
  traces: Trace[]
  focusComment: string | null
  onDigitize: (doc: SourceDoc, pageNo: number, crop: Rect | null) => void
  onVector: (doc: SourceDoc, pageNo: number, crop: Rect | null) => void
  onComment: (selection: PageSelection | null, doc: SourceDoc, pageNo: number) => void
  onBasket: (doc: SourceDoc, pageNo: number, crop: Rect) => void
  onOpenTrace: (traceId: string) => void
  onOpenComment: (commentId: string) => void
  basketFull: boolean
}) {
  const { t } = useTranslation('ecg')
  const sources = useQuery({ queryKey: studioKeys.sources(examId), queryFn: () => listSources(examId) })
  const docs = sources.data ?? []
  const focused = comments.find((c) => c.id === focusComment && c.target === 'page')
  const [docId, setDocId] = useState<string>(focused?.documentId ?? '')
  const [pageNo, setPageNo] = useState(focused?.pageNo ?? 1)
  const [zoom, setZoom] = useState(1)
  const [marking, setMarking] = useState(false)
  const [selection, setSelection] = useState<Shape | null>(null)
  const [drag, setDrag] = useState<Shape | null>(null)
  const start = useRef<{ x: number; y: number; cx: number; cy: number } | null>(null)
  const doc = docs.find((d) => d.documentId === docId) ?? docs[0] ?? null
  useEffect(() => {
    if (focused?.documentId) {
      setDocId(focused.documentId)
      setPageNo(focused.pageNo ?? 1)
    }
  }, [focused?.documentId, focused?.pageNo])
  if (sources.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (sources.isError) return <p className="field-error">{errorMessage(sources.error, t, 'ecg')}</p>
  if (!doc) return <EmptyState compact icon="document" title={t('original.empty')} text={t('original.emptyHint')} />
  const page = Math.min(Math.max(1, pageNo), doc.pageCount)
  const pageComments = comments.filter((c) => c.target === 'page' && c.documentId === doc.documentId && (c.pageNo ?? 1) === page && c.shape)
  const regions = traces.filter((tr) => tr.documentId === doc.documentId && tr.pageNo === page && tr.crop)
  const isPdf = doc.mime === 'application/pdf'
  const rect: Rect | null = selection && selection.kind === 'rect' && selection.w && selection.h ? { x: selection.x, y: selection.y, w: selection.w, h: selection.h } : null

  const point = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const clamp = (v: number) => Math.min(1, Math.max(0, v))
    return { x: clamp((event.clientX - box.left) / (box.width || 1)), y: clamp((event.clientY - box.top) / (box.height || 1)) }
  }
  const down = (event: PointerEvent<HTMLDivElement>) => {
    if (!marking || event.button !== 0) return
    event.currentTarget.setPointerCapture?.(event.pointerId)
    const p = point(event)
    start.current = { ...p, cx: event.clientX, cy: event.clientY }
    setDrag({ kind: 'point', x: p.x, y: p.y, w: null, h: null })
  }
  const move = (event: PointerEvent<HTMLDivElement>) => {
    if (!start.current) return
    const p = point(event)
    const s = start.current
    setDrag({ kind: 'rect', x: Math.min(s.x, p.x), y: Math.min(s.y, p.y), w: Math.abs(p.x - s.x), h: Math.abs(p.y - s.y) })
  }
  const up = (event: PointerEvent<HTMLDivElement>) => {
    const s = start.current
    if (!s) return
    start.current = null
    const moved = Math.hypot(event.clientX - s.cx, event.clientY - s.cy) >= 6
    const p = point(event)
    setDrag(null)
    setSelection(
      moved
        ? { kind: 'rect', x: Math.min(s.x, p.x), y: Math.min(s.y, p.y), w: Math.max(0.005, Math.abs(p.x - s.x)), h: Math.max(0.005, Math.abs(p.y - s.y)) }
        : { kind: 'point', x: s.x, y: s.y, w: null, h: null },
    )
  }
  const shown = drag ?? selection

  return (
    <div className="stack ecg-original-tab">
      <div className="toolbar ecg-toolbar">
        <Select aria-label={t('original.document')} value={doc.documentId} onChange={(e) => { setDocId(e.target.value); setPageNo(1); setSelection(null) }} options={docs.map((d) => ({ value: d.documentId, label: d.label }))} />
        {doc.pageCount > 1 ? (
          <Select aria-label={t('original.page')} value={String(page)} onChange={(e) => { setPageNo(Number(e.target.value)); setSelection(null) }} options={Array.from({ length: doc.pageCount }, (_, i) => ({ value: String(i + 1), label: t('original.pageN', { page: i + 1 }) }))} />
        ) : null}
        <div className="row ecg-zoom" role="group" aria-label={t('original.zoom')}>
          <Button size="small" variant="ghost" aria-label={t('original.zoomOut')} title={t('original.zoomOut')} disabled={zoom <= 1} onClick={() => setZoom((z) => Math.max(1, z - 0.5))}>
            −
          </Button>
          <span className="tiny muted">{Math.round(zoom * 100)} %</span>
          <Button size="small" variant="ghost" aria-label={t('original.zoomIn')} title={t('original.zoomIn')} disabled={zoom >= 4} onClick={() => setZoom((z) => Math.min(4, z + 0.5))}>
            +
          </Button>
        </div>
        <span className="spacer" />
        <div className="seg" role="group" aria-label={t('original.mode')}>
          <button type="button" aria-pressed={!marking} onClick={() => setMarking(false)}>{t('original.navigateMode')}</button>
          <button type="button" aria-pressed={marking} onClick={() => setMarking(true)}>{t('original.markMode')}</button>
        </div>
        <Button size="small" variant="ghost" onClick={() => setSelection({ kind: 'rect', x: 0, y: 0, w: 1, h: 1 })}>
          {t('original.selectPage')}
        </Button>
      </div>
      <p className="muted small">{t(marking ? 'original.hint' : 'original.navigateHint')}</p>
      <div className="ecg-sheet-scroll">
        <div className="ecg-sheet paper" style={{ width: `${zoom * 100}%` }}>
          <img src={pageImageUrl(doc.documentId, page, zoom > 1.5 ? 200 : 110)} alt={t('original.pageAlt', { page })} draggable={false} />
          <div className="ecg-sheet-layer" data-marking={marking} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { start.current = null; setDrag(null) }}>
            {regions.map((tr) => (
              <button key={tr.id} type="button" className="ecg-region" style={vars(tr.crop!)} title={tr.label} aria-label={tr.label} onPointerDown={(e) => e.stopPropagation()} onClick={() => onOpenTrace(tr.id)}>
                <span>{tr.reconstructed ? t('original.regionReconstructed') : t('original.regionVector')}</span>
              </button>
            ))}
            {pageComments.map((c, index) => (
              <button
                key={c.id}
                type="button"
                className={c.shape!.kind === 'rect' ? 'src-mark ecg-mark' : 'ecg-pin'}
                data-level={c.level}
                aria-current={c.id === focusComment ? 'true' : undefined}
                style={vars(c.shape!)}
                title={c.text}
                aria-label={`N${index + 1}: ${c.text.slice(0, 80)}`}
                onPointerDown={(e) => e.stopPropagation()}
                onClick={() => onOpenComment(c.id)}
              >
                <span>{`N${index + 1}`}</span>
              </button>
            ))}
            {shown ? <div className={shown.kind === 'rect' ? 'ecg-select-rect' : 'ecg-select-point'} style={vars(shown)} /> : null}
          </div>
        </div>
      </div>
      <div className="row wrap ecg-selection-bar" aria-live="polite">
        {selection ? (
          <>
            <Badge tone="neutral">{t(selection.kind === 'rect' ? 'original.selectedRegion' : 'original.selectedPoint')}</Badge>
            {canWrite && rect ? (
              <Button size="small" variant="primary" icon="activity" onClick={() => onDigitize(doc, page, rect)}>
                {t('original.digitize')}
              </Button>
            ) : null}
            {canWrite && isPdf ? (
              <Button size="small" onClick={() => onVector(doc, page, rect)}>
                {t('original.vector')}
              </Button>
            ) : null}
            {canWrite ? (
              <Button size="small" icon="note" onClick={() => onComment({ documentId: doc.documentId, pageNo: page, shape: selection }, doc, page)}>
                {t('original.comment')}
              </Button>
            ) : null}
            {rect ? (
              <Button size="small" icon="sparkle" disabled={basketFull} onClick={() => onBasket(doc, page, rect)}>
                {t('basket.add')}
              </Button>
            ) : null}
            <Button size="small" variant="ghost" onClick={() => setSelection(null)}>
              {t('original.clear')}
            </Button>
          </>
        ) : (
          <>
            <span className="muted small">{t('original.noSelection')}</span>
            {canWrite && isPdf ? (
              <Button size="small" onClick={() => onVector(doc, page, null)}>
                {t('original.vectorPage')}
              </Button>
            ) : null}
            {canWrite ? (
              <Button size="small" variant="ghost" icon="note" onClick={() => onComment(null, doc, page)}>
                {t('original.commentPage')}
              </Button>
            ) : null}
          </>
        )}
      </div>
    </div>
  )
}
