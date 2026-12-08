/**
 * Create or edit a personal comment: on the whole exam, on a page of an original report (point/rectangle) or on a
 * curve (lead, time point or window). Level ("Notiz · Interessant · Auffällig · Frage an Arzt") and tags like the
 * imaging review. The text of a saved AI answer stays unchanged (only level and tags).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { parseTags } from '@/core/notes'
import { Button, Dialog, Field, Input, Select, Textarea, useToast } from '@/core/ui'
import { formatSeconds } from './paper'
import { COMMENT_LEVELS, createComment, listTags, studioKeys, updateComment, type Comment, type CommentCreate } from './studio'

/** Where a comment (or a draft anchor) points to, in words. */
export interface AnchorLike {
  target: Comment['target']
  pageNo?: number | null
  shape?: { kind?: 'point' | 'rect' } | null
  traceLabel?: string | null
  lead?: string | null
  fromMs?: number | null
  toMs?: number | null
}

export function commentWhere(anchor: AnchorLike, t: TFunction, locale: string): string {
  if (anchor.target === 'page') {
    const shape = anchor.shape ? ` · ${t(anchor.shape.kind === 'rect' ? 'comments.region' : 'comments.point')}` : ''
    return `${t('comments.wherePage', { page: anchor.pageNo ?? 1 })}${shape}`
  }
  if (anchor.target === 'trace') {
    const lead = anchor.lead ? ` · ${t('trace.lead')} ${anchor.lead}` : ''
    const time =
      anchor.fromMs === null || anchor.fromMs === undefined
        ? ''
        : anchor.toMs !== null && anchor.toMs !== undefined && anchor.toMs !== anchor.fromMs
          ? ` · ${formatSeconds(anchor.fromMs, locale)} – ${formatSeconds(anchor.toMs, locale)}`
          : ` · ${formatSeconds(anchor.fromMs, locale)}`
    return `${t('comments.whereTrace', { trace: anchor.traceLabel ?? '' })}${lead}${time}`
  }
  return t('comments.whereExam')
}

export type CommentAnchor = Omit<CommentCreate, 'text' | 'level' | 'tags' | 'kind' | 'aiSignature'> & { traceLabel?: string | null }

export function CommentDialog({
  examId,
  personId,
  anchor,
  editing,
  onClose,
  onSaved,
}: {
  examId: string
  personId: string
  anchor: CommentAnchor | null
  editing: Comment | null
  onClose: () => void
  onSaved?: (comment: Comment) => void
}) {
  const { t, i18n } = useTranslation('ecg')
  const client = useQueryClient()
  const toast = useToast()
  const [level, setLevel] = useState<Comment['level']>(editing?.level ?? 'info')
  const [tagInput, setTagInput] = useState((editing?.tags ?? []).join(', '))
  const [text, setText] = useState(editing?.text ?? '')
  const tags = useQuery({ queryKey: studioKeys.tags(personId), queryFn: () => listTags(personId) })
  const parsed = parseTags(tagInput)
  const isAi = editing?.kind === 'ai'
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const where = editing
    ? commentWhere(editing, t, locale)
    : anchor
      ? commentWhere({ ...anchor, target: anchor.target ?? 'exam' }, t, locale)
      : t('comments.whereExam')
  const save = useMutation({
    mutationFn: async () => {
      if (editing) return updateComment(editing.id, isAi ? { level, tags: parsed.tags } : { level, tags: parsed.tags, text })
      const { traceLabel: _label, ...rest } = anchor ?? { target: 'exam' as const }
      return createComment(examId, { ...rest, level, tags: parsed.tags, text })
    },
    onSuccess: async (comment) => {
      await Promise.all([['ecg'], ['thea']].map((queryKey) => client.invalidateQueries({ queryKey })))
      toast(t('common:state.saved'))
      onSaved?.(comment)
      onClose()
    },
  })
  const suggestions = (tags.data ?? []).map((entry) => entry.tag).slice(0, 12)
  return (
    <Dialog
      open
      title={editing ? t('comments.edit') : t('comments.new')}
      onClose={onClose}
      width={560}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" busy={save.isPending} disabled={!!parsed.error || (!isAi && !text.trim())} onClick={() => save.mutate()}>
            {t('common:actions.save')}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p className="small">
          <span className="muted">{t('comments.anchor')}:</span> {where}
        </p>
        <Field label={t('comments.level')}>
          <Select value={level} onChange={(e) => setLevel(e.target.value as Comment['level'])} options={COMMENT_LEVELS.map((value) => ({ value, label: t(`comments.levels.${value}`) }))} />
        </Field>
        <Field label={t('comments.tags')} hint={suggestions.length ? `${t('comments.tagSuggestions')}: ${suggestions.join(', ')}` : t('comments.tagsHint')} error={parsed.error ? t('comments.tagError') : undefined}>
          <Input value={tagInput} onChange={(e) => setTagInput(e.target.value)} placeholder="Arzttermin, Frage" />
        </Field>
        {isAi ? (
          <p className="ecg-ai-text small">{editing?.text}</p>
        ) : (
          <Field label={t('comments.text')}>
            <Textarea rows={5} value={text} maxLength={20000} onChange={(e) => setText(e.target.value)} />
          </Field>
        )}
        {save.error ? (
          <p className="field-error" role="alert">
            {errorMessage(save.error, t, 'ecg')}
          </p>
        ) : null}
      </div>
    </Dialog>
  )
}
