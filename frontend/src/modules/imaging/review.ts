/**
 * Review helpers: which comments belong to the shown slice, markers from comment shapes, the automatic viewing
 * progress (batched POSTs while scrolling), JSON downloads and template files. Pure functions are tested in
 * `review.test.ts`.
 */
import { useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useCallback, useEffect, useRef } from 'react'
import {
  imagingKeys,
  recordProgress,
  type ChecklistQuestion,
  type Comment,
  type Frame,
  type Progress,
  type Series,
  type SeriesProgress,
} from './api'
import type { StageMarker } from './ViewerStage'

/** "Zu diesem Bild": slice + range covering the index, the whole series and the whole study. */
export function commentApplies(comment: Pick<Comment, 'scope' | 'seriesId' | 'fromIndex' | 'toIndex'>, seriesId: string, index: number): boolean {
  if (comment.scope === 'study') return true
  if (comment.seriesId !== seriesId) return false
  if (comment.scope === 'series') return true
  const low = comment.fromIndex ?? -1
  const high = comment.toIndex ?? low
  return low <= index && index <= high
}

/** Where a comment applies, for lists: "T2 tra · Schicht 3", "… · Schichten 3–7", "T2 tra", "Ganze Untersuchung". */
export function commentWhere(comment: Comment, t: TFunction): string {
  const series = comment.seriesLabel ?? ''
  if (comment.scope === 'study' || !comment.seriesId) return t('comments.where.study')
  if (comment.scope === 'series') return t('comments.where.series', { series })
  const low = (comment.fromIndex ?? 0) + 1
  const high = (comment.toIndex ?? comment.fromIndex ?? 0) + 1
  if (comment.scope === 'range' && high !== low) return t('comments.where.range', { series, low, high })
  return t('comments.where.slice', { series, slice: low })
}

/** Shapes (point / region) of comments drawn on exactly the shown frame (SOP UID + frame, else stack position). */
export function markersFor(comments: Comment[], frame: Frame | null): StageMarker[] {
  if (!frame) return []
  const out: StageMarker[] = []
  for (const comment of comments) {
    const shape = comment.shape
    if (!shape || comment.seriesId !== frame.seriesId || comment.fromIndex === null) continue
    const matches = comment.sopUid ? comment.sopUid === frame.sopUid && (comment.frame ?? 0) === frame.frame : comment.fromIndex === frame.index
    if (!matches) continue
    const title = comment.title?.trim()
    const line = firstLine(comment.text, 110)
    out.push({
      id: comment.id,
      number: out.length + 1,
      x: shape.x,
      y: shape.y,
      w: shape.kind === 'rect' ? (shape.w ?? 0) : undefined,
      h: shape.kind === 'rect' ? (shape.h ?? 0) : undefined,
      title: title ? (line ? `${title} – ${line}` : title) : line,
      kind: comment.kind === 'ai' ? 'ai' : 'user',
    })
  }
  return out
}

/** A comment with a point or region, as a stop of the "Bildpunkte" navigator. */
export interface PointStop {
  comment: Comment
  seriesId: string
  index: number
  /** position of the series in the study's series list (navigation order) */
  order: number
}

/** All comments with a shape, in series order, then slice, then creation (one stop per comment). */
export function pointStops(comments: Comment[], series: Array<Pick<Series, 'id'>>): PointStop[] {
  const order = new Map(series.map((s, i) => [s.id, i]))
  return comments
    .filter((c) => c.shape && c.seriesId && c.fromIndex !== null && order.has(c.seriesId))
    .map((c) => ({ comment: c, seriesId: c.seriesId!, index: c.fromIndex!, order: order.get(c.seriesId!)! }))
    .sort((a, b) => a.order - b.order || a.index - b.index || a.comment.createdAt.localeCompare(b.comment.createdAt))
}

/** Number of different slices that carry points. */
export function stopSlices(stops: PointStop[]): number {
  return new Set(stops.map((s) => `${s.seriesId}:${s.index}`)).size
}

/** The next (+1) or previous (-1) slice with points, seen from the shown slice; null at the end. */
export function nextStop(stops: PointStop[], current: { order: number; index: number } | null, direction: 1 | -1): PointStop | null {
  if (!stops.length) return null
  if (!current) return direction === 1 ? stops[0]! : stops[stops.length - 1]!
  const after = (s: PointStop) => s.order > current.order || (s.order === current.order && s.index > current.index)
  const before = (s: PointStop) => s.order < current.order || (s.order === current.order && s.index < current.index)
  if (direction === 1) return stops.find(after) ?? null
  const earlier = stops.filter(before)
  return earlier.length ? earlier[earlier.length - 1]! : null
}

/** Card heading: the comment's own title, else where it applies ("T2 tra · Schicht 3"). */
export function commentHeading(comment: Comment, t: TFunction): { heading: string; sub: string | null } {
  const title = comment.title?.trim()
  const where = commentWhere(comment, t)
  return title ? { heading: title, sub: where } : { heading: where, sub: null }
}

export function firstLine(text: string, length = 90): string {
  const line = text.split('\n').map((l) => l.trim()).find(Boolean) ?? ''
  return line.length > length ? `${line.slice(0, length)}…` : line
}

/** Merge closed ranges ([[0, 2], [3, 5]] -> [[0, 5]]). */
export function mergeRanges(ranges: Array<[number, number]>): Array<[number, number]> {
  const sorted = ranges.map(([a, b]) => [Math.min(a, b), Math.max(a, b)] as [number, number]).sort((a, b) => a[0] - b[0])
  const out: Array<[number, number]> = []
  for (const [low, high] of sorted) {
    const last = out[out.length - 1]
    if (last && low <= last[1] + 1) last[1] = Math.max(last[1], high)
    else out.push([low, high])
  }
  return out
}

export const rangeCount = (ranges: Array<[number, number]>) => ranges.reduce((sum, [low, high]) => sum + high - low + 1, 0)

/** Recompute the study totals after one series changed (keeps the cache in sync without refetching). */
export function withSeriesProgress(progress: Progress, item: SeriesProgress): Progress {
  const series = progress.series.some((s) => s.seriesId === item.seriesId)
    ? progress.series.map((s) => (s.seriesId === item.seriesId ? item : s))
    : [...progress.series, item]
  return {
    ...progress,
    series,
    seriesViewed: series.filter((s) => s.status !== 'unseen').length,
    seriesComplete: series.filter((s) => s.status === 'complete').length,
    framesViewed: series.reduce((sum, s) => sum + s.viewedCount, 0),
  }
}

const FLUSH_MS = 2500

/**
 * Records every displayed slice (only with write access) and sends them in batches: every 2.5 s while scrolling,
 * on series change and when the viewer closes. The server merges idempotently; the answer updates the cache.
 */
export function useProgressTracker(studyId: string, frame: Frame | null, enabled: boolean): void {
  const queryClient = useQueryClient()
  const pending = useRef(new Map<string, Set<number>>())
  const timer = useRef<number | null>(null)

  const flush = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current)
      timer.current = null
    }
    const batches = [...pending.current.entries()]
    pending.current.clear()
    for (const [seriesId, indices] of batches) {
      if (!indices.size) continue
      recordProgress(seriesId, [...indices])
        .then((item) => {
          queryClient.setQueryData<Progress>(imagingKeys.progress(studyId), (current) => (current ? withSeriesProgress(current, item) : current))
        })
        .catch(() => {
          /* progress is a convenience: a failed batch is simply recorded again next time the slice is shown */
        })
    }
  }, [queryClient, studyId])

  useEffect(() => {
    if (!enabled || !frame) return
    if (pending.current.size > 0 && !pending.current.has(frame.seriesId)) flush() // another series: send the old one now
    const set = pending.current.get(frame.seriesId) ?? new Set<number>()
    set.add(frame.index)
    pending.current.set(frame.seriesId, set)
    if (timer.current === null) timer.current = window.setTimeout(flush, FLUSH_MS)
  }, [enabled, frame, flush])

  useEffect(() => flush, [flush])
}

/** Save JSON as a file (blob URL + temporary link). */
export function downloadJson(filename: string, data: unknown): void {
  const blob = new Blob([`${JSON.stringify(data, null, 2)}\n`], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function safeFileName(text: string): string {
  return (
    text
      .normalize('NFKD')
      .replace(/\p{M}/gu, '')
      .replace(/[^a-zA-Z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .toLowerCase()
      .slice(0, 60) || 'untersuchung'
  )
}

export const TEMPLATE_FORMAT = 'gesundheitsakte.imaging-checklist'

export interface TemplateFile {
  format: typeof TEMPLATE_FORMAT
  version: 1
  name: string
  questions: Array<{ question: string; hint: string }>
}

export function templateFile(name: string, questions: ChecklistQuestion[]): TemplateFile {
  return { format: TEMPLATE_FORMAT, version: 1, name, questions: questions.map((q) => ({ question: q.question, hint: q.hint ?? '' })) }
}

/** Lenient template reader: our format, or any `{name?, questions: [{question|title|text, hint?}]}`. */
export function parseTemplateFile(text: string): { name: string; questions: ChecklistQuestion[] } | null {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    return null
  }
  if (!data || typeof data !== 'object') return null
  const record = data as Record<string, unknown>
  const raw = Array.isArray(record.questions) ? record.questions : Array.isArray(data) ? (data as unknown[]) : null
  if (!raw) return null
  const questions: ChecklistQuestion[] = []
  for (const entry of raw) {
    if (typeof entry === 'string' && entry.trim()) {
      questions.push({ question: entry.trim().slice(0, 500), hint: '' })
      continue
    }
    if (!entry || typeof entry !== 'object') continue
    const item = entry as Record<string, unknown>
    const question = [item.question, item.title, item.text].find((v) => typeof v === 'string' && v.trim()) as string | undefined
    if (!question) continue
    const hint = typeof item.hint === 'string' ? item.hint : ''
    questions.push({ question: question.trim().slice(0, 500), hint: hint.trim().slice(0, 4000) })
  }
  if (!questions.length) return null
  const name = typeof record.name === 'string' && record.name.trim() ? record.name.trim().slice(0, 200) : ''
  return { name, questions: questions.slice(0, 200) }
}

export function seriesById(series: Series[]): Map<string, Series> {
  return new Map(series.map((s) => [s.id, s]))
}
