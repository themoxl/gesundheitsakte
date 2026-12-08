/**
 * "Kommentare" (DICOM-Viewer's right column): on top "Punkt setzen" / "Kommentar" and the "Bildpunkte" navigator
 * (every comment with a point or region, ‹ › jumps to the previous/next slice with points), below the views
 * "Zu diesem Bild" / "Alle Kommentare" with level, tag and origin filters and the comments as collapsible cards:
 * number like the pin in the image, title (or where it applies), level, tags, text, who wrote it (you or the AI).
 * Writing and editing happens in the comment dialog (`CommentDialog`).
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDateTime } from '@/core/format'
import { Badge, EmptyState, LoadingLine, Select, useToast, type Tone } from '@/core/ui'
import {
  COMMENT_LEVELS,
  createComment,
  deleteComment,
  imagingError,
  imagingKeys,
  type Comment,
  type CommentLevel,
  type Frame,
  type Series,
} from './api'
import { commentApplies, commentHeading, commentWhere, nextStop, pointStops, stopSlices, type PointStop } from './review'
import { seriesShort } from './SeriesList'
import { ToolIcon } from './ToolIcon'

export interface CommentFilters {
  view: 'here' | 'all'
  level: CommentLevel | ''
  tag: string
  origin: '' | 'user' | 'ai'
}

export const EMPTY_FILTERS: CommentFilters = { view: 'here', level: '', tag: '', origin: '' }

export function levelTone(level: CommentLevel): Tone {
  return level === 'flagged' ? 'warn' : level === 'info' ? 'neutral' : 'accent'
}

const SCOPE_ORDER: Record<Comment['scope'], number> = { slice: 0, range: 1, series: 2, study: 3 }

function CommentCard({
  comment,
  number,
  active,
  open,
  canWrite,
  onActive,
  onEdit,
  onDelete,
  onJump,
  busy,
}: {
  comment: Comment
  /** number of its pin on the shown slice */
  number: number | null
  active: boolean
  open: boolean
  canWrite: boolean
  onActive: () => void
  onEdit: () => void
  onDelete: () => void
  onJump: (() => void) | null
  busy: boolean
}) {
  const { t } = useTranslation('imaging')
  const ref = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (active) ref.current?.scrollIntoView?.({ block: 'nearest' })
  }, [active])
  const { heading, sub } = commentHeading(comment, t)
  const ai = comment.kind === 'ai'
  return (
    <li ref={ref} className="img-comment" data-level={comment.level} data-kind={ai ? 'ai' : 'user'} aria-current={active ? 'true' : undefined}>
      <details open={open}>
        <summary onClick={onActive}>
          {number !== null ? (
            <span className="img-ordinal" data-kind={ai ? 'ai' : 'user'} title={t('comments.pinHere', { number })}>
              {number}
            </span>
          ) : comment.shape ? (
            <span className="img-ordinal img-ordinal-elsewhere" title={t(comment.shape.kind === 'rect' ? 'comments.hasRegion' : 'comments.hasPoint')}>
              <ToolIcon name="crosshair" />
            </span>
          ) : null}
          <span className="img-comment-heading">
            <strong>{heading}</strong>
            {sub ? <span className="tiny muted">{sub}</span> : null}
          </span>
          <span className="img-chevron" aria-hidden="true">
            <ToolIcon name="chevron" />
          </span>
        </summary>
        <div className="img-comment-body">
          <div className="img-comment-chips">
            <Badge tone={levelTone(comment.level)}>{t(`comments.levels.${comment.level}`)}</Badge>
            {ai ? <span className="badge ki">{t('comments.aiBadge')}</span> : null}
            {comment.tags.map((tag) => (
              <span key={tag} className="badge neutral">
                {tag}
              </span>
            ))}
          </div>
          {comment.text ? <p className="img-comment-text">{comment.text}</p> : <p className="muted small">{t('comments.noText')}</p>}
          <div className="row img-comment-foot">
            <span className="tiny muted">
              {ai ? t('comments.byAi', { model: comment.aiModel ?? '' }) : t('comments.byYou')} · {formatDateTime(comment.updatedAt)}
            </span>
            <span className="spacer" />
            {onJump ? (
              <button type="button" className="text-btn" onClick={onJump} title={t('comments.jumpHint', { where: commentWhere(comment, t) })}>
                {t('comments.jump')}
              </button>
            ) : null}
            {canWrite ? (
              <>
                <button type="button" className="text-btn" onClick={onEdit} disabled={busy}>
                  {t('common:actions.edit')}
                </button>
                <button type="button" className="text-btn img-danger-text" onClick={onDelete} disabled={busy}>
                  {t('common:actions.delete')}
                </button>
              </>
            ) : null}
          </div>
        </div>
      </details>
    </li>
  )
}

/** "Bildpunkte": every comment with a point or region; choose one or step slice by slice. */
function PointNavigator({
  stops,
  seriesList,
  current,
  onJump,
}: {
  stops: PointStop[]
  seriesList: Series[]
  current: { order: number; index: number } | null
  onJump: (stop: PointStop) => void
}) {
  const { t } = useTranslation('imaging')
  const bySeries = new Map(seriesList.map((s) => [s.id, s]))
  const previous = nextStop(stops, current, -1)
  const next = nextStop(stops, current, 1)
  const slices = stopSlices(stops)
  return (
    <section className="img-points-nav" aria-label={t('points.title')}>
      <h3>
        <ToolIcon name="crosshair" />
        {t('points.title')}
      </h3>
      {stops.length ? (
        <>
          <div className="img-points-row">
            <select
              className="input"
              aria-label={t('points.choose')}
              value=""
              onChange={(e) => {
                const stop = stops.find((s) => s.comment.id === e.target.value)
                if (stop) onJump(stop)
              }}
            >
              <option value="">{t('points.placeholder', { count: slices })}</option>
              {stops.map((stop) => {
                const series = bySeries.get(stop.seriesId)
                const name = stop.comment.title?.trim() || stop.comment.text.split('\n')[0]?.slice(0, 50) || t('comments.noText')
                return (
                  <option key={stop.comment.id} value={stop.comment.id}>
                    {`${name} – ${series ? seriesShort(series, t) : ''} · ${t('points.slice', { slice: stop.index + 1 })}${stop.comment.kind === 'ai' ? ` · ${t('comments.aiBadge')}` : ''}`}
                  </option>
                )
              })}
            </select>
            <button type="button" className="icon-btn" aria-label={t('points.previous')} title={t('points.previous')} disabled={!previous} onClick={() => previous && onJump(previous)}>
              <ToolIcon name="left" />
            </button>
            <button type="button" className="icon-btn" aria-label={t('points.next')} title={t('points.next')} disabled={!next} onClick={() => next && onJump(next)}>
              <ToolIcon name="right" />
            </button>
          </div>
          <p className="tiny muted">{t('points.hint')}</p>
        </>
      ) : (
        <p className="small muted">{t('points.empty')}</p>
      )}
    </section>
  )
}

export function CommentsTab({
  studyId,
  seriesList,
  series,
  frame,
  comments,
  loading,
  canWrite,
  pointMode,
  markerNumbers,
  filters,
  onFilters,
  activeId,
  onActive,
  onPoint,
  onNew,
  onEdit,
  onJump,
}: {
  studyId: string
  seriesList: Series[]
  series: Series | null
  frame: Frame | null
  comments: Comment[]
  loading: boolean
  canWrite: boolean
  pointMode: boolean
  /** comment id -> number of its pin on the shown slice */
  markerNumbers: Map<string, number>
  filters: CommentFilters
  onFilters: (patch: Partial<CommentFilters>) => void
  activeId: string | null
  onActive: (id: string | null) => void
  onPoint: () => void
  onNew: () => void
  onEdit: (comment: Comment) => void
  onJump: (seriesId: string, index: number, commentId: string) => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const index = frame?.index ?? null

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.comments(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.marks(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
    await queryClient.invalidateQueries({ queryKey: ['imaging', 'comment-tags'] })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  const remove = useMutation({
    mutationFn: (comment: Comment) => deleteComment(comment.id).then(() => comment),
    onSuccess: async (comment) => {
      await invalidate()
      notify(t('comments.deleted'), {
        // an AI comment cannot be recreated without its signature: no undo for it
        action:
          comment.kind === 'ai'
            ? undefined
            : {
                label: t('comments.undo'),
                onClick: () => {
                  const { scope, seriesId, fromIndex, toIndex, sopUid, frame: frameNo, shape: oldShape, level, tags: oldTags, text, title } = comment
                  void createComment(studyId, { scope, seriesId, fromIndex, toIndex, sopUid, frame: frameNo, shape: oldShape, level, tags: oldTags, text, title }).then(
                    invalidate,
                  )
                },
              },
      })
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const here = useMemo(
    () =>
      series && index !== null
        ? comments
            .filter((c) => commentApplies(c, series.id, index))
            .sort((a, b) => {
              const na = markerNumbers.get(a.id) ?? Number.MAX_SAFE_INTEGER
              const nb = markerNumbers.get(b.id) ?? Number.MAX_SAFE_INTEGER
              return na - nb || SCOPE_ORDER[a.scope] - SCOPE_ORDER[b.scope] || a.createdAt.localeCompare(b.createdAt)
            })
        : comments.filter((c) => c.scope === 'study'),
    [comments, series, index, markerNumbers],
  )
  const stops = useMemo(() => pointStops(comments, seriesList), [comments, seriesList])
  const order = series ? seriesList.findIndex((s) => s.id === series.id) : -1
  const current = order >= 0 && index !== null ? { order, index } : null
  const base = filters.view === 'here' ? here : comments
  const shown = base.filter(
    (c) =>
      (!filters.level || c.level === filters.level) &&
      (!filters.origin || (c.kind === 'ai' ? 'ai' : 'user') === filters.origin) &&
      (!filters.tag || c.tags.some((tag) => tag.toLocaleLowerCase() === filters.tag.toLocaleLowerCase())),
  )
  const studyTags = [...new Set(comments.flatMap((c) => c.tags))].sort((a, b) => a.localeCompare(b, 'de'))
  const hasAi = comments.some((c) => c.kind === 'ai')
  // "Zu diesem Bild": open when there are few; "Alle": only the active one
  const openAll = filters.view === 'here' && shown.length <= 3

  return (
    <div className="stack img-tab img-comments-tab">
      {canWrite ? (
        <div className="img-comment-actions-top">
          <button type="button" className="btn small primary" aria-pressed={pointMode} onClick={onPoint} disabled={!frame}>
            <ToolIcon name="crosshair" />
            {pointMode ? t('points.placing') : t('points.set')}
          </button>
          <button type="button" className="btn small" onClick={onNew}>
            <ToolIcon name="comment" />
            {t('comments.addShort')}
          </button>
        </div>
      ) : null}
      <PointNavigator stops={stops} seriesList={seriesList} current={current} onJump={(stop) => onJump(stop.seriesId, stop.index, stop.comment.id)} />
      <section className="stack img-comment-section">
        <div className="seg img-comment-views" role="group" aria-label={t('comments.views')}>
          <button type="button" aria-pressed={filters.view === 'here'} onClick={() => onFilters({ view: 'here' })}>
            {t('comments.here')} <span className="muted num">{here.length}</span>
          </button>
          <button type="button" aria-pressed={filters.view === 'all'} onClick={() => onFilters({ view: 'all' })}>
            {t('comments.all')} <span className="muted num">{comments.length}</span>
          </button>
        </div>
        <div className="img-comment-filters" data-columns={hasAi ? 3 : 2}>
          <Select
            aria-label={t('comments.filterLevel')}
            value={filters.level}
            onChange={(e) => onFilters({ level: e.target.value as CommentLevel | '' })}
            options={[{ value: '', label: t('comments.allLevels') }, ...COMMENT_LEVELS.map((level) => ({ value: level, label: t(`comments.levels.${level}`) }))]}
          />
          <Select
            aria-label={t('comments.filterTag')}
            value={filters.tag}
            onChange={(e) => onFilters({ tag: e.target.value })}
            options={[{ value: '', label: t('comments.allTags') }, ...studyTags.map((tag) => ({ value: tag, label: tag }))]}
          />
          {hasAi ? (
            <Select
              aria-label={t('comments.filterOrigin')}
              value={filters.origin}
              onChange={(e) => onFilters({ origin: e.target.value as CommentFilters['origin'] })}
              options={[
                { value: '', label: t('comments.origin.all') },
                { value: 'user', label: t('comments.origin.user') },
                { value: 'ai', label: t('comments.origin.ai') },
              ]}
            />
          ) : null}
        </div>
        {loading ? <LoadingLine label={t('common:state.loading')} /> : null}
        {!loading && shown.length === 0 ? (
          <EmptyState
            compact
            icon="note"
            title={base.length ? t('comments.noMatch') : filters.view === 'here' ? t('comments.emptyHere') : t('comments.empty')}
            text={!base.length && canWrite ? t('comments.emptyHint') : undefined}
          />
        ) : null}
        {shown.length ? (
          <ul className="img-comments" aria-label={filters.view === 'here' ? t('comments.here') : t('comments.all')}>
            {shown.map((comment) => (
              <CommentCard
                key={comment.id}
                comment={comment}
                number={markerNumbers.get(comment.id) ?? null}
                active={comment.id === activeId}
                open={openAll || comment.id === activeId}
                canWrite={canWrite}
                busy={remove.isPending}
                onActive={() => onActive(comment.id)}
                onEdit={() => onEdit(comment)}
                onDelete={() => remove.mutate(comment)}
                onJump={
                  comment.scope === 'study' || !comment.seriesId || (series && index !== null && commentApplies(comment, series.id, index))
                    ? null // already on this slice
                    : () => onJump(comment.seriesId!, comment.fromIndex ?? index ?? 0, comment.id)
                }
              />
            ))}
          </ul>
        ) : null}
      </section>
    </div>
  )
}
