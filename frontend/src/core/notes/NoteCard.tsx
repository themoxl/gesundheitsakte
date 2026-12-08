/** One note: level, tags, anchor, text; inline edit (NoteEditor) and delete with version check. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Button, cx, IconButton, PersonBadge, useToast } from '@/core/ui'
import { anchorLabel, conflictCurrent, levelTone, notesKeys, type NoteRead } from './model'
import { NoteEditor } from './NoteEditor'

export interface NoteCardProps {
  note: NoteRead
  canWrite?: boolean
  /** Show "Zum Eintrag" with the resolved target (global notes page). */
  showTarget?: boolean
  person?: { displayName: string; color?: string | null } | null
  highlighted?: boolean
  onAnchorClick?: (anchor: Record<string, unknown>) => void
}

export function NoteCard({ note, canWrite = false, showTarget = false, person, highlighted = false, onAnchorClick }: NoteCardProps) {
  const { t } = useTranslation('notes')
  const queryClient = useQueryClient()
  const notify = useToast()
  const [editing, setEditing] = useState(false)
  const [deleteConflict, setDeleteConflict] = useState<NoteRead | null>(null)
  const anchor = anchorLabel(note.anchor, t)

  const remove = useMutation({
    mutationFn: (version: number) =>
      unwrap(api.DELETE('/api/v1/notes/{note_id}', { params: { path: { note_id: note.id }, query: { version } } })),
    onSuccess: async () => {
      setDeleteConflict(null)
      await queryClient.invalidateQueries({ queryKey: notesKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      notify(t('deleted'))
    },
    onError: (error) => {
      const current = conflictCurrent(error)
      if (current) setDeleteConflict(current)
      else notify(errorMessage(error, t), { tone: 'error' })
    },
  })

  return (
    <li
      id={`note-${note.id}`}
      className={cx('notes-item', highlighted && 'is-highlighted')}
      data-level={note.level}
      aria-current={highlighted || undefined}
    >
      <div className="notes-meta">
        <div className="row wrap notes-badges">
          {person && <PersonBadge name={person.displayName} color={person.color} />}
          <Badge tone={levelTone(note.level)}>{t(`levels.${note.level}`)}</Badge>
          {note.tags.map((tag) => (
            <Badge key={tag} tone="neutral" className="notes-tag">
              {tag}
            </Badge>
          ))}
        </div>
        {canWrite && !editing && (
          <div className="row notes-actions">
            <IconButton icon="pencil" label={t('edit')} onClick={() => setEditing(true)} />
            <IconButton icon="trash" label={t('delete')} disabled={remove.isPending} onClick={() => remove.mutate(note.version)} />
          </div>
        )}
      </div>
      {anchor &&
        (onAnchorClick && note.anchor ? (
          <button type="button" className="text-btn notes-anchor" onClick={() => note.anchor && onAnchorClick(note.anchor)}>
            {t('anchor.at', { label: anchor })}
          </button>
        ) : (
          <span className="notes-anchor tiny muted">{t('anchor.at', { label: anchor })}</span>
        ))}
      {editing ? (
        <NoteEditor note={note} autoFocus onSaved={() => setEditing(false)} onCancel={() => setEditing(false)} />
      ) : (
        <p className="notes-text">{note.text}</p>
      )}
      {deleteConflict && (
        <div className="notes-conflict" role="alert">
          <p className="notes-conflict-title">{t('conflict.deleteText')}</p>
          <p className="notes-text">{deleteConflict.text}</p>
          <div className="row wrap">
            <Button size="small" variant="danger" busy={remove.isPending} onClick={() => remove.mutate(deleteConflict.version)}>
              {t('conflict.deleteAnyway')}
            </Button>
            <Button
              size="small"
              variant="ghost"
              onClick={() => {
                setDeleteConflict(null)
                void queryClient.invalidateQueries({ queryKey: notesKeys.all })
              }}
            >
              {t('conflict.keepNote')}
            </Button>
          </div>
        </div>
      )}
      <div className="notes-foot tiny muted">
        <time dateTime={note.updatedAt}>{formatDateTime(note.updatedAt)}</time>
        {note.version > 1 && <span>{t('edited')}</span>}
        {showTarget && (
          <span className="notes-target">
            {note.targetUrl ? (
              <Link to={note.targetUrl}>{t('toTarget', { label: note.targetLabel || t(`targetTypes.${note.targetType}`, { defaultValue: note.targetType }) })}</Link>
            ) : (
              <span>{note.targetLabel || t(`targetTypes.${note.targetType}`, { defaultValue: note.targetType })}</span>
            )}
          </span>
        )}
      </div>
    </li>
  )
}
