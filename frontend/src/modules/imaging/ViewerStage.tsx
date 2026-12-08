/**
 * The image stage (`.viewer-stage`): float32 frame -> windowed RGBA on an offscreen canvas (color frames: the
 * decoded PNG as it is) -> drawn with physical aspect, zoom and pan (DICOM-Viewer colorPixels/draw/imageRect). Pointer drag per tool (works with
 * touch through pointer events + capture), wheel = slices, Ctrl+wheel = zoom. Comment markers (points and
 * regions) are an HTML layer like DICOM-Viewer's pins: a ring with a small number label, amber for own comments,
 * violet for saved AI comments and dashed violet for AI suggestions not yet taken over. "Punkt setzen" (point
 * tool) sets a point on click and a region when dragged; a tip at the bottom says so and offers "Abbrechen".
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { formatNumber } from '@/core/format'
import type { Frame } from './api'
import type { Tool } from './useViewer'
import { dragWindow, imageRect, renderRgba, toImagePoint, type WindowState } from './windowing'

export interface StageMarker {
  id: string
  number: number
  x: number
  y: number
  /** region (normalised width/height); a point without */
  w?: number
  h?: number
  title: string
  /** own comment (amber), saved AI comment (violet) or AI suggestion (dashed violet, label "K1") */
  kind?: 'user' | 'ai' | 'suggestion'
  /** visible label; default: the number */
  label?: string
}

/** A picked point or region on the shown slice, normalised to 0..1. */
export interface StageShape {
  kind: 'point' | 'rect'
  x: number
  y: number
  w?: number
  h?: number
}

const clamp01 = (value: number) => Math.min(1, Math.max(0, value))

/** Region from two corner points (any drag direction), clamped to the image. */
export function regionFrom(a: { x: number; y: number }, b: { x: number; y: number }): StageShape {
  const x0 = clamp01(Math.min(a.x, b.x))
  const y0 = clamp01(Math.min(a.y, b.y))
  const x1 = clamp01(Math.max(a.x, b.x))
  const y1 = clamp01(Math.max(a.y, b.y))
  const r = (v: number) => Math.round(v * 10000) / 10000
  return { kind: 'rect', x: r(x0), y: r(y0), w: r(x1 - x0), h: r(y1 - y0) }
}

export interface ViewerStageProps {
  frame: Frame | null
  loading: boolean
  error: string | null
  window: WindowState
  zoom: number
  pan: { x: number; y: number }
  tool: Tool
  index: number
  count: number
  seriesLabel: string
  seriesMeta: string
  presetLabel: string
  /** shown instead of window and VOI for color frames, e.g. "Farbe (RGB)" */
  colorLabel?: string
  markers: StageMarker[]
  /** AI point suggestions on this slice (not yet saved) */
  suggestions?: StageMarker[]
  draft: StageShape | null
  /** the shown slice is in "Markierte Bilder" */
  marked?: boolean
  activeMarker?: string | null
  emptyText?: string
  onGoTo: (index: number) => void
  onStep: (delta: number) => void
  onZoom: (zoom: number) => void
  onPan: (pan: { x: number; y: number }) => void
  onWindow: (window: WindowState) => void
  onPick: (shape: StageShape) => void
  onMarker: (id: string) => void
  onSuggestion?: (id: string) => void
  /** leaves "Punkt setzen" (button in the tip) */
  onCancelPoint?: () => void
}

interface Drag {
  id: number
  x: number
  y: number
  zoom: number
  window: WindowState
  pan: { x: number; y: number }
  index: number
  mode: Tool
  /** point tool: start of a possible region (image coordinates, may lie outside 0..1) */
  start?: { x: number; y: number }
}

function context2d(canvas: HTMLCanvasElement | null, alpha = true): CanvasRenderingContext2D | null {
  if (!canvas) return null
  try {
    return canvas.getContext('2d', { alpha })
  } catch {
    return null // jsdom and very old browsers
  }
}

const REGION_MIN_PX = 6

/** Window values: integers for MR/CT ranges, three decimals for small (e.g. PET/normalised) ranges. */
export const windowNumber = (value: number) => formatNumber(Math.abs(value) >= 10 ? Math.round(value) : Math.round(value * 1000) / 1000)

export function ViewerStage(props: ViewerStageProps) {
  const { frame, window: win, zoom, pan, tool, index, count, markers, draft } = props
  const { t } = useTranslation('imaging')
  const stageRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const pixelCanvas = useMemo(() => document.createElement('canvas'), [])
  const [size, setSize] = useState({ width: 0, height: 0 })
  const [painted, setPainted] = useState(0)
  const [liveRegion, setLiveRegion] = useState<StageShape | null>(null)
  const drag = useRef<Drag | null>(null)
  const latest = useRef(props)
  latest.current = props
  const wheel = useRef({ delta: 0, time: 0 })

  const rect = frame ? imageRect(frame, size, zoom, pan) : null

  // stage size
  useEffect(() => {
    const stage = stageRef.current
    if (!stage) return
    const measure = () => setSize({ width: stage.clientWidth, height: stage.clientHeight })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(stage)
    return () => observer.disconnect()
  }, [])

  // window/frame -> offscreen RGBA; a color frame is copied as it is (no window)
  useEffect(() => {
    if (!frame) return
    const ctx = context2d(pixelCanvas, false)
    if (!ctx) return
    pixelCanvas.width = frame.cols
    pixelCanvas.height = frame.rows
    if (frame.color) {
      if (!frame.image) return
      ctx.drawImage(frame.image, 0, 0, frame.cols, frame.rows)
    } else {
      const image = ctx.createImageData(frame.cols, frame.rows)
      renderRgba(frame.pixels, image.data, win.center, win.width, frame.voi, frame.inverted)
      ctx.putImageData(image, 0, 0)
    }
    setPainted((n) => n + 1)
  }, [frame, win.center, win.width, pixelCanvas])

  // draw on the visible canvas
  useEffect(() => {
    const canvas = canvasRef.current
    const ctx = context2d(canvas)
    if (!canvas || !ctx) return
    const dpr = globalThis.devicePixelRatio || 1
    const w = Math.round(size.width * dpr)
    const h = Math.round(size.height * dpr)
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.width, size.height) // stage background = --viewport
    if (!frame || !rect || !painted) return
    ctx.imageSmoothingEnabled = true
    ctx.drawImage(pixelCanvas, rect.x, rect.y, rect.width, rect.height)
  }, [frame, rect?.x, rect?.y, rect?.width, rect?.height, size, painted, pixelCanvas])

  // wheel: slices (30-delta accumulation), Ctrl+wheel zoom - needs a non-passive listener
  useEffect(() => {
    const stage = stageRef.current
    if (!stage) return
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const p = latest.current
      if (!p.frame || (event.target as Element | null)?.closest?.('button')) return
      if (event.ctrlKey) {
        p.onZoom(p.zoom * Math.exp(-event.deltaY * 0.006))
        return
      }
      const now = performance.now()
      const state = wheel.current
      if (now - state.time > 140 || Math.sign(event.deltaY) !== Math.sign(state.delta)) state.delta = 0
      state.time = now
      state.delta += event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 80 : 1)
      if (Math.abs(state.delta) >= 30) {
        p.onStep(Math.sign(state.delta))
        state.delta = 0
      }
    }
    stage.addEventListener('wheel', onWheel, { passive: false })
    return () => stage.removeEventListener('wheel', onWheel)
  }, [])

  const local = (event: ReactPointerEvent) => {
    const box = stageRef.current?.getBoundingClientRect()
    return { x: event.clientX - (box?.left ?? 0), y: event.clientY - (box?.top ?? 0) }
  }

  /** Image coordinates without clamping (a region may be dragged beyond the image edge). */
  const imagePoint = (event: ReactPointerEvent) => {
    if (!rect || !rect.width || !rect.height) return null
    const { x, y } = local(event)
    return { x: (x - rect.x) / rect.width, y: (y - rect.y) / rect.height }
  }

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!frame || drag.current || event.button !== 0 || (event.target as Element).closest('button, .img-place-tip')) return
    event.preventDefault()
    stageRef.current?.focus({ preventScroll: true })
    if (tool === 'point') {
      const { x, y } = local(event)
      if (!toImagePoint(rect, x, y)) return // starts outside the image
      const start = imagePoint(event)
      if (!start) return
      drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, zoom, window: win, pan, index, mode: tool, start }
      try {
        stageRef.current?.setPointerCapture(event.pointerId)
      } catch {
        /* not supported (jsdom) */
      }
      return
    }
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, zoom, window: win, pan, index, mode: tool }
    try {
      stageRef.current?.setPointerCapture(event.pointerId)
    } catch {
      /* not supported (jsdom) */
    }
  }

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== event.pointerId) return
    const p = latest.current
    const dx = event.clientX - d.x
    const dy = event.clientY - d.y
    if (d.mode === 'point') {
      const now = imagePoint(event)
      if (d.start && now && Math.hypot(dx, dy) > REGION_MIN_PX) setLiveRegion(regionFrom(d.start, now))
      return
    }
    if (d.mode === 'stack') {
      const target = Math.max(0, Math.min(p.count - 1, d.index + Math.trunc(dy / 13)))
      if (target !== p.index) p.onGoTo(target)
    } else if (d.mode === 'pan') p.onPan({ x: d.pan.x + dx, y: d.pan.y + dy })
    else if (d.mode === 'zoom') p.onZoom(d.zoom * Math.exp(-dy / 160))
    else if (d.mode === 'window' && p.frame && !p.frame.color) p.onWindow(dragWindow(d.window, dx, dy, p.frame.voi, p.frame.defaultWidth))
  }

  const endDrag = (event?: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current
    drag.current = null
    if (!d || d.mode !== 'point' || !d.start) return
    setLiveRegion(null)
    if (!event || event.type !== 'pointerup') return // cancelled
    const now = imagePoint(event)
    const moved = Math.hypot(event.clientX - d.x, event.clientY - d.y) > REGION_MIN_PX
    if (moved && now) {
      const region = regionFrom(d.start, now)
      if ((region.w ?? 0) > 0.005 && (region.h ?? 0) > 0.005) {
        props.onPick(region)
        return
      }
    }
    props.onPick({ kind: 'point', x: Math.round(clamp01(d.start.x) * 10000) / 10000, y: Math.round(clamp01(d.start.y) * 10000) / 10000 })
  }

  const pos = (point: { x: number; y: number }) =>
    rect ? { left: `${rect.x + rect.width * point.x}px`, top: `${rect.y + rect.height * point.y}px` } : { left: '-9999px', top: '-9999px' }
  const box = (shape: { x: number; y: number; w?: number; h?: number }) =>
    rect
      ? {
          left: `${rect.x + rect.width * shape.x}px`,
          top: `${rect.y + rect.height * shape.y}px`,
          width: `${rect.width * (shape.w ?? 0)}px`,
          height: `${rect.height * (shape.h ?? 0)}px`,
        }
      : { left: '-9999px', top: '-9999px', width: '0px', height: '0px' }
  const shownDraft = liveRegion ?? draft

  const showStatus = props.error ?? (props.loading ? t('viewer.loading') : !frame && !count ? props.emptyText : null)

  return (
    <div
      ref={stageRef}
      className="viewer-stage img-stage"
      data-tool={tool}
      tabIndex={0}
      role="application"
      aria-label={t('viewer.stageLabel')}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onLostPointerCapture={() => {
        if (drag.current?.mode !== 'point') drag.current = null
      }}
    >
      <canvas ref={canvasRef} className="img-canvas" aria-hidden="true" />
      <div className="img-markers">
        {[...markers, ...(props.suggestions ?? [])].map((marker) => {
          const kind = marker.kind ?? 'user'
          const label = marker.label ?? String(marker.number)
          const name =
            kind === 'suggestion'
              ? t('viewer.suggestion', { label })
              : t(marker.w !== undefined ? 'viewer.markerRegion' : 'viewer.marker', { number: marker.number })
          const onClick = () => (kind === 'suggestion' ? props.onSuggestion?.(marker.id) : props.onMarker(marker.id))
          const edge = [marker.x > 0.86 ? 'right' : '', marker.y < 0.08 ? 'top' : ''].filter(Boolean).join(' ') || undefined
          const active = props.activeMarker === marker.id || undefined
          return marker.w !== undefined && marker.h !== undefined ? (
            <span key={marker.id} className="img-region" style={box(marker)} data-kind={kind} data-active={active}>
              <button
                type="button"
                className="img-pin img-region-pin"
                data-kind={kind}
                data-label={label}
                title={marker.title}
                aria-label={name}
                onClick={onClick}
              />
            </span>
          ) : (
            <button
              key={marker.id}
              type="button"
              className="img-pin"
              style={pos(marker)}
              data-kind={kind}
              data-label={label}
              data-edge={edge}
              title={marker.title}
              data-active={active}
              aria-label={name}
              onClick={onClick}
            />
          )
        })}
        {shownDraft && shownDraft.kind === 'rect' ? (
          <span className="img-region draft" style={box(shownDraft)} aria-label={t('viewer.draftRegion')} role="img" />
        ) : shownDraft ? (
          <span className="img-pin draft" style={pos(shownDraft)} aria-label={t('viewer.draftPoint')} role="img" />
        ) : null}
      </div>
      <div className="viewer-overlay img-ov-tl">
        <div>{props.seriesLabel}</div>
        <div>{props.seriesMeta}</div>
        {frame ? <div>{t('viewer.matrix', { cols: frame.cols, rows: frame.rows })}</div> : null}
      </div>
      <div className="viewer-overlay img-ov-tr">
        <div>{count ? t('viewer.position', { index: index + 1, count }) : '–'}</div>
        {props.marked ? <div className="img-ov-marked">★ {t('marks.markedBadge')}</div> : null}
        {markers.length ? <div className="img-ov-points">{t('viewer.pointCount', { count: markers.length })}</div> : null}
        <div>{t('viewer.zoomValue', { value: Math.round(zoom * 100) })}</div>
      </div>
      <div className="viewer-overlay img-ov-bl">
        {frame?.color ? <div>{props.colorLabel}</div> : null}
        {frame && !frame.color ? <div>{t('viewer.windowValue', { width: windowNumber(win.width), center: windowNumber(win.center) })}</div> : null}
        {frame && !frame.color ? <div>{frame.voi}</div> : null}
      </div>
      <div className="viewer-overlay img-ov-br">
        <div>{props.presetLabel}</div>
      </div>
      {frame ? (
        <>
          <div className="viewer-overlay img-dir img-dir-left">{frame.left}</div>
          <div className="viewer-overlay img-dir img-dir-right">{frame.right}</div>
          <div className="viewer-overlay img-dir img-dir-top">{frame.top}</div>
          <div className="viewer-overlay img-dir img-dir-bottom">{frame.bottom}</div>
        </>
      ) : null}
      {tool === 'point' && frame ? (
        <div className="img-place-tip" role="status">
          <span>{t('viewer.placeTip')}</span>
          {props.onCancelPoint ? (
            <button type="button" onClick={props.onCancelPoint}>
              {t('common:actions.cancel')}
            </button>
          ) : null}
        </div>
      ) : null}
      {showStatus ? (
        <div className="img-status" role="status">
          {showStatus}
        </div>
      ) : null}
    </div>
  )
}
