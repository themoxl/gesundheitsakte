/**
 * "Kommentare": all comments of the exam - on original pages (point/region), on curves (lead, time point or window)
 * and on the whole exam - with filters (target, level, tag, own/KI) and jumps to the anchor. Saved AI answers are
 * marked "KI" (dashed violet) and keep their text.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Button, EmptyState, Select, type Tone } from '@/core/ui'
import { commentWhere } from './CommentDialog'
import { COMMENT_LEVELS, deleteComment, type Comment, type CommentLevel, type CommentTarget } from './studio'

export const levelTone = (level: CommentLevel): Tone => (level === 'flagged' ? 'warn' : level === 'info' ? 'neutral' : 'accent')

export function CommentsTab({
  comments,
  canWrite,
  focusComment,
  onNew,
  onEdit,
  onJump,
}: {
  comments: Comment[]
  canWrite: boolean
  focusComment: string | null
  onNew: () => void
  onEdit: (comment: Comment) => void
  onJump: (comment: Comment) => void
}) {
  const { t, i18n } = useTranslation('ecg')
  const client = useQueryClient()
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const [target, setTarget] = useState<CommentTarget | ''>('')
  const [level, setLevel] = useState<CommentLevel | ''>('')
  const [tag, setTag] = useState('')
  const [kind, setKind] = useState<'' | 'user' | 'ai'>('')
  const remove = useMutation({
    mutationFn: deleteComment,
    onSuccess: () => Promise.all([['ecg'], ['thea']].map((queryKey) => client.invalidateQueries({ queryKey }))),
  })
  const tags = [...new Set(comments.flatMap((c) => c.tags))].sort((a, b) => a.localeCompare(b))
  const shown = comments.filter(
    (c) => (!target || c.target === target) && (!level || c.level === level) && (!kind || c.kind === kind) && (!tag || c.tags.some((x) => x.toLocaleLowerCase() === tag.toLocaleLowerCase())),
  )
  const counts = { '': comments.length, page: 0, trace: 0, exam: 0 } as Record<string, number>
  for (const c of comments) counts[c.target] += 1
  return (
    <div className="stack ecg-comments">
      <div className="row wrap ecg-chips" role="group" aria-label={t('comments.filterTarget')}>
        {(['', 'page', 'trace', 'exam'] as const).map((value) => (
          <button key={value || 'all'} type="button" className={`status-chip${value ? '' : ' all'}`} aria-pressed={target === value} onClick={() => setTarget(value)}>
            {t(`comments.targets.${value || 'all'}`)} <span className="count">{counts[value]}</span>
          </button>
        ))}
      </div>
      <div className="toolbar ecg-toolbar">
        <Select aria-label={t('comments.level')} value={level} onChange={(e) => setLevel(e.target.value as CommentLevel | '')} options={[{ value: '', label: t('comments.allLevels') }, ...COMMENT_LEVELS.map((value) => ({ value, label: t(`comments.levels.${value}`) }))]} />
        <Select aria-label={t('comments.tags')} value={tag} onChange={(e) => setTag(e.target.value)} options={[{ value: '', label: t('comments.allTags') }, ...tags.map((value) => ({ value, label: value }))]} />
        <Select aria-label={t('comments.kind')} value={kind} onChange={(e) => setKind(e.target.value as '' | 'user' | 'ai')} options={[{ value: '', label: t('comments.allKinds') }, { value: 'user', label: t('comments.kinds.user') }, { value: 'ai', label: t('comments.kinds.ai') }]} />
        <span className="spacer" />
        {canWrite ? (
          <Button size="small" icon="plus" onClick={onNew}>
            {t('comments.newExam')}
          </Button>
        ) : null}
      </div>
      {remove.error ? <p className="field-error">{errorMessage(remove.error, t, 'ecg')}</p> : null}
      {shown.length === 0 ? (
        <EmptyState compact icon="note" title={comments.length ? t('comments.noneFiltered') : t('comments.empty')} text={comments.length ? undefined : t('comments.emptyHint')} />
      ) : (
        <ul className="ecg-comment-list" aria-label={t('comments.all')}>
          {shown.map((c) => (
            <li key={c.id} className={`ecg-comment${c.kind === 'ai' ? ' is-ki' : ''}`} data-level={c.level} aria-current={c.id === focusComment ? 'true' : undefined}>
              <div className="row wrap">
                <Badge tone={levelTone(c.level)}>{t(`comments.levels.${c.level}`)}</Badge>
                {c.kind === 'ai' ? <Badge tone="ki">{t('comments.kiBadge')}</Badge> : null}
                <span className="spacer" />
                <span className="tiny muted">{formatDateTime(c.updatedAt)}</span>
              </div>
              <button type="button" className="text-btn small ecg-comment-where" onClick={() => onJump(c)} title={t('comments.jump')}>
                {commentWhere(c, t, locale)}
              </button>
              <p className={c.kind === 'ai' ? 'ecg-ai-text' : 'ecg-comment-text'}>{c.text || <span className="muted">{t('comments.noText')}</span>}</p>
              {c.tags.length ? (
                <div className="row wrap">
                  {c.tags.map((x) => (
                    <span key={x} className="badge neutral">
                      {x}
                    </span>
                  ))}
                </div>
              ) : null}
              {canWrite ? (
                <div className="row">
                  <button type="button" className="text-btn" onClick={() => onEdit(c)}>
                    {t('common:actions.edit')}
                  </button>
                  <button type="button" className="text-btn ecg-danger-text" disabled={remove.isPending} onClick={() => remove.mutate(c.id)}>
                    {t('common:actions.delete')}
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
