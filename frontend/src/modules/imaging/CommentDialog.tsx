/**
 * Comment editor as a dialog (DICOM-Viewer "Kommentar hinzufügen"): opened by "Kommentar", by a point/region set
 * with "Punkt setzen" and by "Bearbeiten" on a card. Fields: title ("Bereich", e.g. "Halsgefäße"), scope, level,
 * range, text and tags. The point can be set again from the dialog (it closes while you click into the image and
 * comes back). A saved AI comment keeps its text exactly as the guard let it through; title, level, tags and the
 * point stay editable. The draft lives in the page, so it survives closing the dialog and switching tabs.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { parseTags } from '@/core/notes'
import { Badge, Button, Dialog, Field, Input, Select, Textarea, useToast } from '@/core/ui'
import {
  COMMENT_LEVELS,
  COMMENT_SCOPES,
  createComment,
  imagingError,
  imagingKeys,
  listCommentTags,
  updateComment,
  type Comment,
  type CommentCreate,
  type CommentLevel,
  type CommentScope,
  type CommentUpdate,
  type Frame,
  type Series,
} from './api'
import { ToolIcon } from './ToolIcon'
import type { StageShape } from './ViewerStage'

export interface CommentDraft {
  editingId: string | null
  scope: CommentScope
  fromIndex: number
  toIndex: number
  level: CommentLevel
  title: string
  tagInput: string
  text: string
  removeShape: boolean
}

export const emptyCommentDraft = (index = 0): CommentDraft => ({
  editingId: null,
  scope: 'slice',
  fromIndex: index,
  toIndex: index,
  level: 'info',
  title: '',
  tagInput: '',
  text: '',
  removeShape: false,
})

export const TITLE_MAX = 120

/** Draft for editing an existing comment. */
export function draftFrom(comment: Comment, index: number): CommentDraft {
  return {
    editingId: comment.id,
    scope: comment.scope,
    fromIndex: comment.fromIndex ?? index,
    toIndex: comment.toIndex ?? comment.fromIndex ?? index,
    level: comment.level,
    title: comment.title ?? '',
    tagInput: comment.tags.join(', '),
    text: comment.text,
    removeShape: false,
  }
}

function shapeText(shape: StageShape, t: TFunction): string {
  return shape.kind === 'rect'
    ? t('comments.regionSet', { w: Math.round((shape.w ?? 0) * 100), h: Math.round((shape.h ?? 0) * 100) })
    : t('notes.pointSet', { x: Math.round(shape.x * 100), y: Math.round(shape.y * 100) })
}

export function CommentDialog({
  open,
  onClose,
  studyId,
  personId,
  series,
  frame,
  comments,
  shape,
  draft,
  onDraft,
  onPickShape,
  onClearShape,
  onSaved,
}: {
  open: boolean
  onClose: () => void
  studyId: string
  personId: string | null
  series: Series | null
  frame: Frame | null
  comments: Comment[]
  /** point or region set with "Punkt setzen" for this draft (on the shown slice) */
  shape: StageShape | null
  draft: CommentDraft
  onDraft: (patch: Partial<CommentDraft> | null) => void
  /** closes the dialog for "Punkt setzen"; the page reopens it after the click */
  onPickShape: () => void
  onClearShape: () => void
  onSaved: (comment: Comment) => void
}) {
  const { t } = useTranslation('imaging')
  const id = useId()
  const queryClient = useQueryClient()
  const notify = useToast()
  const tags = useQuery({ queryKey: imagingKeys.tags(personId ?? ''), queryFn: () => listCommentTags(personId!), enabled: open && personId !== null })
  const editing = draft.editingId ? (comments.find((c) => c.id === draft.editingId) ?? null) : null
  const isAi = editing?.kind === 'ai'
  const index = frame?.index ?? null
  const count = series?.frameCount ?? 0
  const parsed = parseTags(draft.tagInput)
  const anchored = draft.scope === 'slice' || draft.scope === 'range'
  const current = parsed.tags.map((tag) => tag.toLocaleLowerCase())
  const lastToken = draft.tagInput.split(',').pop()?.trim().toLocaleLowerCase() ?? ''
  const studyTags = [...new Set(comments.flatMap((c) => c.tags))]
  const suggestions = [...new Set([...(tags.data ?? []).map((x) => x.tag), ...studyTags])]
  const offered = suggestions
    .filter((tag) => !current.includes(tag.toLocaleLowerCase()) && (!lastToken || tag.toLocaleLowerCase().startsWith(lastToken)))
    .slice(0, 8)
  const addTag = (tag: string) => {
    const tokens = draft.tagInput.split(',').map((s) => s.trim())
    if (lastToken && !parsed.tags.map((x) => x.toLocaleLowerCase()).includes(lastToken)) tokens.pop()
    onDraft({ tagInput: [...tokens.filter(Boolean), tag].join(', ') + ', ' })
  }
  const existingShape = editing?.shape && !draft.removeShape && !shape ? editing.shape : null
  const invalidRange = draft.scope === 'range' && (draft.fromIndex < 0 || draft.toIndex < 0 || draft.fromIndex >= count || draft.toIndex >= count)
  const needsSeries = draft.scope !== 'study' && !series
  const tagError = parsed.error ? t(`comments.tagError.${parsed.error}`) : null
  const slice = frame ? frame.index + 1 : null
  const where = series ? t('comments.dialogWhere', { series: series.label, slice: slice ?? '–', count }) : t('notes.noSeries')

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.comments(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.marks(studyId) })
    await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
    await queryClient.invalidateQueries({ queryKey: ['imaging', 'comment-tags'] })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  const save = useMutation({
    mutationFn: async () => {
      const low = Math.min(draft.fromIndex, draft.toIndex)
      const high = Math.max(draft.fromIndex, draft.toIndex)
      const title = draft.title.trim() || null
      if (editing) {
        const sameScope = editing.scope === draft.scope
        const body: CommentUpdate = {
          title,
          level: draft.level,
          tags: parsed.tags,
          ...(isAi ? {} : { text: draft.text.trim() }),
          ...(sameScope && draft.scope !== 'range' ? {} : { scope: draft.scope }),
          ...(draft.scope === 'range' ? { fromIndex: low, toIndex: high } : {}),
          ...(draft.scope === 'range' && !sameScope ? { seriesId: editing.seriesId ?? series?.id ?? null } : {}),
          ...(draft.scope === 'slice' && !sameScope ? { seriesId: series?.id ?? null, fromIndex: index ?? 0 } : {}),
          ...(draft.scope === 'series' && !sameScope ? { seriesId: editing.seriesId ?? series?.id ?? null } : {}),
        }
        if (anchored && shape && frame) {
          // a new point on the shown slice: the comment moves there
          Object.assign(body, { shape, sopUid: frame.sopUid || null, frame: frame.frame })
          if (draft.scope === 'slice') Object.assign(body, { scope: 'slice', seriesId: frame.seriesId, fromIndex: frame.index })
        } else if (draft.removeShape || !anchored) {
          if (editing.shape) body.shape = null
        }
        return updateComment(editing.id, body)
      }
      const body: CommentCreate = {
        scope: draft.scope,
        seriesId: draft.scope === 'study' ? null : (series?.id ?? null),
        fromIndex: draft.scope === 'slice' ? (index ?? 0) : draft.scope === 'range' ? low : null,
        toIndex: draft.scope === 'range' ? high : null,
        sopUid: anchored && frame?.sopUid && (shape || draft.scope === 'slice') ? frame.sopUid : null,
        frame: anchored && frame && (shape || draft.scope === 'slice') ? frame.frame : null,
        shape: anchored && shape ? shape : null,
        level: draft.level,
        title,
        tags: parsed.tags,
        text: draft.text.trim(),
      }
      return createComment(studyId, body)
    },
    onSuccess: async (comment) => {
      const wasEditing = editing !== null
      onDraft(null)
      onClearShape()
      onSaved(comment)
      await invalidate()
      notify(wasEditing ? t('comments.saved') : t('comments.added'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const shownShape = shape ?? existingShape
  const canSave = !needsSeries && !invalidRange && !tagError && (isAi || draft.text.trim().length > 0)
  const title = editing ? (isAi ? t('comments.editAiTitle') : t('comments.editTitle')) : t('comments.newTitle')

  return (
    <Dialog open={open} title={title} onClose={onClose} width={520}>
      <form
        className="img-comment-editor"
        aria-label={title}
        onSubmit={(e) => {
          e.preventDefault()
          if (canSave) save.mutate()
        }}
      >
        <p className="img-dialog-where small muted">{where}</p>
        {anchored ? (
          <div className="img-comment-shape" data-set={shownShape ? true : undefined}>
            <ToolIcon name="crosshair" />
            {shownShape ? (
              <>
                <span className="small">{shapeText(shownShape as StageShape, t)}</span>
                <span className="spacer" />
                <Button size="small" variant="ghost" onClick={onPickShape} disabled={!frame}>
                  {t('comments.moveShape')}
                </Button>
                <Button
                  size="small"
                  variant="ghost"
                  onClick={() => {
                    if (shape) onClearShape()
                    else onDraft({ removeShape: true })
                  }}
                >
                  {t('comments.removeShape')}
                </Button>
              </>
            ) : (
              <>
                <span className="small muted">{t('comments.noShape')}</span>
                <span className="spacer" />
                <Button size="small" variant="ghost" onClick={onPickShape} disabled={!frame}>
                  {t('comments.pickShape')}
                </Button>
              </>
            )}
          </div>
        ) : null}
        <Field label={t('comments.title')} hint={t('comments.titleHint')}>
          <Input value={draft.title} maxLength={TITLE_MAX} onChange={(e) => onDraft({ title: e.target.value })} placeholder={t('comments.titlePlaceholder')} />
        </Field>
        <div className="field-row">
          <Field label={t('comments.scope')}>
            <Select
              value={draft.scope}
              onChange={(e) => onDraft({ scope: e.target.value as CommentScope })}
              options={COMMENT_SCOPES.map((scope) => ({
                value: scope,
                label: scope === 'slice' && slice && !editing ? t('comments.scopes.sliceAt', { slice }) : t(`comments.scopes.${scope}`),
              }))}
            />
          </Field>
          <Field label={t('comments.level')}>
            <Select
              value={draft.level}
              onChange={(e) => onDraft({ level: e.target.value as CommentLevel })}
              options={COMMENT_LEVELS.map((level) => ({ value: level, label: t(`comments.levels.${level}`) }))}
            />
          </Field>
        </div>
        {draft.scope === 'range' ? (
          <div className="field-row">
            <Field label={t('comments.from')} error={invalidRange ? t('comments.rangeError', { count }) : undefined}>
              <Input
                type="number"
                min={1}
                max={count || undefined}
                value={draft.fromIndex + 1}
                onChange={(e) => onDraft({ fromIndex: Number(e.target.value) - 1 })}
              />
            </Field>
            <Field label={t('comments.to')}>
              <Input type="number" min={1} max={count || undefined} value={draft.toIndex + 1} onChange={(e) => onDraft({ toIndex: Number(e.target.value) - 1 })} />
            </Field>
          </div>
        ) : null}
        {isAi && editing ? (
          <div className="img-ai-locked">
            <span className="badge ki">{t('comments.aiBadge')}</span>
            <p className="img-comment-text">{editing.text}</p>
            <p className="tiny muted">{t('comments.aiLocked')}</p>
          </div>
        ) : (
          <Field label={t('comments.text')}>
            <Textarea
              rows={5}
              value={draft.text}
              maxLength={20000}
              onChange={(e) => onDraft({ text: e.target.value })}
              placeholder={t('comments.placeholder')}
              autoFocus
            />
          </Field>
        )}
        <div className="field">
          <label htmlFor={`${id}-tags`}>
            {t('comments.tags')} <small className="muted">{t('comments.tagsHint')}</small>
          </label>
          <input
            id={`${id}-tags`}
            className="input"
            value={draft.tagInput}
            onChange={(e) => onDraft({ tagInput: e.target.value })}
            aria-invalid={tagError ? true : undefined}
            aria-describedby={tagError ? `${id}-tags-error` : undefined}
            autoComplete="off"
          />
          {tagError ? (
            <span id={`${id}-tags-error`} className="field-error" role="alert">
              {tagError}
            </span>
          ) : null}
          {offered.length ? (
            <div className="img-tag-suggestions" aria-label={t('comments.tagSuggestions')}>
              {offered.map((tag) => (
                <button key={tag} type="button" className="status-chip" onClick={() => addTag(tag)}>
                  + {tag}
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <div className="row img-comment-buttons">
          {editing ? <Badge tone="neutral">{t('comments.editing')}</Badge> : null}
          <span className="spacer" />
          <Button
            variant="ghost"
            size="small"
            onClick={() => {
              // "Abbrechen" discards; closing with × or Escape keeps the draft for later
              onDraft(null)
              onClearShape()
              onClose()
            }}
          >
            {t('common:actions.cancel')}
          </Button>
          <Button type="submit" variant="primary" size="small" busy={save.isPending} disabled={!canSave}>
            {editing ? t('common:actions.save') : t('comments.add')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
