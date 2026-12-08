/**
 * "KI" tab (DICOM-Viewer Quellenkorb): up to six slices with their window (color slices go in true color, without a
 * window - with a hint that screenshots may carry burned-in text), a question (ready-made ones as chips), the shared
 * egress preview (`@/core/ai`, always shown - also for local providers), then sending exactly the confirmed package
 * (`/imaging/ai/ask` with previewId + sha256). The answer is AI output (dashed violet, "keine Befundung"): the model
 * may only describe what is visible in neutral words; the server-side guard replaces anything else.
 *
 * With "KI darf Bildpunkte setzen" the model may also return points (slice, position, short title, one or two
 * sentences). They appear as dashed violet "K1 …" pins on their slice and in the list here; only "Übernehmen" saves
 * one as an AI comment (signed by the server, text not editable). The answer itself can be saved the same way.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/core/api'
import { aiErrorMessage, useEgressPreview } from '@/core/ai'
import { formatNumber } from '@/core/format'
import { Button, Checkbox, EmptyState, Field, IconButton, Textarea, useToast } from '@/core/ui'
import { aiAsk, aiPreview, createComment, imagingError, imagingKeys, previewUrl, type AiAnswer, type AiPoint, type CommentCreate } from './api'
import { ToolIcon } from './ToolIcon'

export const MAX_BASKET = 6

export interface BasketItem {
  seriesId: string
  seriesLabel: string
  index: number
  count: number
  /** window of the slice; null for color slices (rendered as they are) */
  center: number | null
  width: number | null
  color?: boolean
}

export const basketKey = (item: { seriesId: string; index: number }) => `${item.seriesId}:${item.index}`

/** Kept by the page so it survives switching tabs (the context panel renders only the active tab). */
export interface BasketDraft {
  question: string
  includeNotes: boolean
  /** let the model suggest points */
  points: boolean
  answer: AiAnswer | null
  /** the question the answer belongs to (title of a saved answer) */
  asked: string
  /** the answer was saved as an AI comment */
  answerSaved: boolean
  /** signatures of point suggestions already taken over or dismissed */
  handled: string[]
}

export const EMPTY_DRAFT: BasketDraft = { question: '', includeNotes: true, points: false, answer: null, asked: '', answerSaved: false, handled: [] }

/** Suggestions still open (not taken over, not dismissed), labelled K1, K2 … in the order of the answer. */
export function openSuggestions(draft: BasketDraft): Array<{ point: AiPoint; label: string }> {
  const points = draft.answer?.points ?? []
  return points.map((point, i) => ({ point, label: `K${i + 1}` })).filter(({ point }) => !draft.handled.includes(point.signature))
}

/** Imaging codes (frame selection) first, then the shared AI codes (ai_off, local_only, preview_stale ...). */
function basketError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const own = t(`imaging:errors.${error.code}`, { defaultValue: '' })
    if (own) return own
  }
  return aiErrorMessage(error, t)
}

const QUICK = ['points', 'plane', 'structures', 'series', 'doctor'] as const

export function BasketTab({
  studyId,
  personId,
  items,
  current,
  canWrite,
  onAddCurrent,
  onRemove,
  onClear,
  onJump,
  draft,
  onDraft,
  seriesLabel,
}: {
  studyId: string
  personId: string | null
  items: BasketItem[]
  /** the shown slice: already selected? */
  current: { inBasket: boolean; full: boolean; available: boolean }
  canWrite: boolean
  onAddCurrent: () => void
  onRemove: (key: string) => void
  onClear: () => void
  onJump: (seriesId: string, index: number) => void
  draft: BasketDraft
  onDraft: (patch: Partial<BasketDraft>) => void
  seriesLabel: (seriesId: string) => string
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const { question, includeNotes, points, answer } = draft
  const egress = useEgressPreview()
  const [sending, setSending] = useState(false)

  const ask = useMutation({
    mutationFn: async () => {
      onDraft({ answer: null, answerSaved: false, handled: [] })
      const preview = await egress.confirm(
        () =>
          aiPreview({
            personId: personId ?? '',
            studyId,
            question: question.trim(),
            includeNotes,
            points,
            frames: items.map((item) => ({ seriesId: item.seriesId, index: item.index, center: item.center, width: item.width })),
          }),
        { always: true },
      )
      if (!preview) return null
      setSending(true)
      try {
        return await aiAsk(preview)
      } finally {
        setSending(false)
      }
    },
    onSuccess: (data) => {
      if (data) onDraft({ answer: data, asked: question.trim() })
    },
  })

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.comments(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  /** Where a saved answer applies: one slice, one series or the whole study. */
  const answerAnchor = (): Pick<CommentCreate, 'scope' | 'seriesId' | 'fromIndex' | 'toIndex'> => {
    const series = new Set(items.map((i) => i.seriesId))
    if (items.length === 1) return { scope: 'slice', seriesId: items[0]!.seriesId, fromIndex: items[0]!.index, toIndex: null }
    if (series.size === 1) return { scope: 'series', seriesId: items[0]!.seriesId, fromIndex: null, toIndex: null }
    return { scope: 'study', seriesId: null, fromIndex: null, toIndex: null }
  }

  const saveAnswer = useMutation({
    mutationFn: () => {
      if (!answer) throw new Error('no answer')
      return createComment(studyId, {
        ...answerAnchor(),
        kind: 'ai',
        aiSignature: answer.signature,
        aiModel: answer.aiModel,
        title: draft.asked.slice(0, 120) || null,
        level: 'info',
        tags: [],
        text: answer.text,
      })
    },
    onSuccess: async () => {
      onDraft({ answerSaved: true })
      await invalidate()
      notify(t('ki.answerSaved'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const takeOver = useMutation({
    mutationFn: async (list: AiPoint[]) => {
      for (const point of list) {
        await createComment(studyId, {
          scope: 'slice',
          seriesId: point.seriesId,
          fromIndex: point.index,
          toIndex: null,
          sopUid: point.sopUid ?? null,
          frame: point.frame ?? null,
          shape: { kind: 'point', x: point.x, y: point.y },
          kind: 'ai',
          aiSignature: point.signature,
          aiModel: answer?.aiModel ?? null,
          title: point.title || null,
          level: 'info',
          tags: [],
          text: point.text,
        })
      }
      return list
    },
    onSuccess: async (list) => {
      onDraft({ handled: [...draft.handled, ...list.map((p) => p.signature)] })
      await invalidate()
      notify(t('ki.pointsSaved', { count: list.length }))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const canPreview = items.length > 0 && question.trim().length > 0 && personId !== null
  const hasColor = items.some((item) => item.color)
  const open = openSuggestions(draft)

  return (
    <div className="stack img-tab img-ki">
      <p className="muted small">{t('ki.intro', { max: MAX_BASKET })}</p>
      <div className="img-ki-add">
        <Button size="small" onClick={onAddCurrent} disabled={!current.available || current.inBasket || current.full}>
          <ToolIcon name="plus" />
          {current.inBasket ? t('ki.currentIn') : t('ki.addCurrent')}
        </Button>
        {items.length > 0 ? (
          <>
            <span className="muted tiny">{t('basket.count', { count: items.length, max: MAX_BASKET })}</span>
            <span className="spacer" />
            <Button size="small" variant="ghost" onClick={onClear}>
              {t('basket.clear')}
            </Button>
          </>
        ) : null}
      </div>
      {items.length === 0 ? (
        <EmptyState compact icon="image" title={t('basket.empty')} text={t('basket.emptyHint')} />
      ) : (
        <ul className="img-basket" aria-label={t('basket.title')}>
          {items.map((item, i) => (
            <li key={basketKey(item)} className="img-basket-item">
              <button type="button" className="img-basket-jump" onClick={() => onJump(item.seriesId, item.index)} title={t('ki.showSlice')}>
                <img
                  className="img-basket-thumb"
                  src={previewUrl(
                    item.seriesId,
                    item.index,
                    item.center !== null && item.width !== null ? { center: item.center, width: item.width } : null,
                    160,
                  )}
                  alt=""
                  loading="lazy"
                />
              </button>
              <span className="img-basket-info">
                <strong>
                  <span className="img-basket-id">B{i + 1}</span> {item.seriesLabel}
                </strong>
                <span className="muted tiny">{t('basket.slice', { index: item.index + 1, count: item.count })}</span>
                <span className="muted tiny">
                  {item.center === null || item.width === null
                    ? t('basket.colorSlice')
                    : t('viewer.windowValue', { width: formatNumber(item.width), center: formatNumber(item.center) })}
                </span>
              </span>
              <IconButton icon="x" label={t('basket.remove')} onClick={() => onRemove(basketKey(item))} />
            </li>
          ))}
        </ul>
      )}
      {hasColor ? (
        <div className="note-strip info">
          <p>{t('basket.colorNotice')}</p>
        </div>
      ) : null}
      <div className="img-ki-quick" role="group" aria-label={t('ki.quickLabel')}>
        {QUICK.map((key) => (
          <button
            key={key}
            type="button"
            className="status-chip"
            onClick={() => onDraft({ question: t(`ki.quick.${key}.question`), ...(key === 'structures' ? { points: true } : {}) })}
          >
            {t(`ki.quick.${key}.label`)}
          </button>
        ))}
      </div>
      <Field label={t('basket.question')}>
        <Textarea rows={3} value={question} maxLength={4000} onChange={(e) => onDraft({ question: e.target.value })} placeholder={t('basket.questionPlaceholder')} />
      </Field>
      <Checkbox label={t('basket.includeNotes')} checked={includeNotes} onChange={(e) => onDraft({ includeNotes: e.target.checked })} />
      <Checkbox label={t('ki.allowPoints')} checked={points} onChange={(e) => onDraft({ points: e.target.checked })} />
      {ask.error ? (
        <p className="img-tech-error small" role="alert">
          {basketError(ask.error, t)}
        </p>
      ) : null}
      <Button variant="primary" onClick={() => ask.mutate()} disabled={!canPreview || ask.isPending} busy={egress.busy || sending}>
        {t('basket.preview')}
      </Button>
      <p className="muted tiny">{t('basket.boundary')}</p>
      {answer ? (
        <section className="img-ai-answer" aria-live="polite">
          <div className="row">
            <span className="badge ki">{t('basket.answerLabel')}</span>
            <span className="muted tiny">
              {answer.provider} · {answer.model}
            </span>
          </div>
          <p className="img-ai-text">{answer.text}</p>
          {answer.replaced ? <p className="muted tiny">{t('basket.replaced')}</p> : null}
          {answer.warning ? <p className="muted tiny">{answer.warning}</p> : null}
          {canWrite && !answer.replaced ? (
            <div className="row">
              {draft.answerSaved ? (
                <span className="small muted">✓ {t('ki.answerSaved')}</span>
              ) : (
                <Button size="small" onClick={() => saveAnswer.mutate()} busy={saveAnswer.isPending}>
                  {t('ki.saveAnswer')}
                </Button>
              )}
            </div>
          ) : null}
        </section>
      ) : null}
      {answer && (answer.points?.length ?? 0) > 0 ? (
        <section className="img-ki-points" aria-label={t('ki.pointsTitle')}>
          <div className="row">
            <h3>{t('ki.pointsTitle')}</h3>
            <span className="spacer" />
            {canWrite && open.length > 1 ? (
              <Button size="small" onClick={() => takeOver.mutate(open.map((o) => o.point))} busy={takeOver.isPending}>
                {t('ki.takeAll', { count: open.length })}
              </Button>
            ) : null}
          </div>
          <p className="tiny muted">{t('ki.pointsHint')}</p>
          {open.length === 0 ? <p className="small muted">{t('ki.pointsDone')}</p> : null}
          <ul className="img-ki-point-list">
            {open.map(({ point, label }) => (
              <li key={point.signature} className="img-ki-point">
                <span className="img-ordinal" data-kind="suggestion">
                  {label}
                </span>
                <div className="img-ki-point-body">
                  <strong>{point.title}</strong>
                  <span className="tiny muted">
                    {seriesLabel(point.seriesId)} · {t('points.slice', { slice: point.index + 1 })}
                  </span>
                  <p className="small">{point.text}</p>
                  <div className="row img-ki-point-actions">
                    <button type="button" className="text-btn" onClick={() => onJump(point.seriesId, point.index)}>
                      {t('comments.jump')}
                    </button>
                    {canWrite ? (
                      <button type="button" className="text-btn" onClick={() => takeOver.mutate([point])} disabled={takeOver.isPending}>
                        {t('ki.takeOver')}
                      </button>
                    ) : null}
                    <button type="button" className="text-btn muted" onClick={() => onDraft({ handled: [...draft.handled, point.signature] })}>
                      {t('ki.dismiss')}
                    </button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {egress.dialog}
    </div>
  )
}
