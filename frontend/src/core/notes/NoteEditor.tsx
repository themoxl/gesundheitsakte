/**
 * Create or edit one note (text, level, tags). Editing sends the note's `version`; a 409 `version_conflict`
 * shows both versions side by side ("Deine Fassung" / "Zuletzt gespeichert") with "Meine behalten" and
 * "Gespeicherte übernehmen" – the conflict UX of DICOM-Viewer's notes.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Button, Select, Textarea } from '@/core/ui'
import { conflictCurrent, levelTone, NOTE_LEVELS, notesKeys, parseTags, type NoteLevel, type NoteRead } from './model'

export interface NoteEditorProps {
  /** Existing note to edit; omit to create a new note on `(targetType, targetId)`. */
  note?: NoteRead
  targetType?: string
  targetId?: string
  /** Stored with new notes (e.g. `{ page: 3 }`). */
  anchor?: Record<string, unknown> | null
  /** A purpose-specific note form. Only the text is editable; new notes receive these tags. */
  textOnly?: { label: string; submitLabel: string; tags: string[] }
  compact?: boolean
  autoFocus?: boolean
  onSaved?: (note: NoteRead) => void
  onCancel?: () => void
}

interface Draft {
  text: string
  level: NoteLevel
  tagInput: string
}

function draftOf(note?: NoteRead): Draft {
  return { text: note?.text ?? '', level: note?.level ?? 'info', tagInput: (note?.tags ?? []).join(', ') }
}

function VersionView({ title, text, level, tags, when }: { title: string; text: string; level: NoteLevel; tags: string[]; when?: string }) {
  const { t } = useTranslation('notes')
  return (
    <section className="notes-version">
      <div className="eyebrow">{title}</div>
      <div className="row wrap">
        <Badge tone={levelTone(level)}>{t(`levels.${level}`)}</Badge>
        {tags.map((tag) => (
          <Badge key={tag} tone="neutral">
            {tag}
          </Badge>
        ))}
      </div>
      <p className="notes-text">{text || '–'}</p>
      {when && <span className="tiny muted">{formatDateTime(when)}</span>}
    </section>
  )
}

export function NoteEditor({ note, targetType, targetId, anchor = null, textOnly, compact = false, autoFocus = false, onSaved, onCancel }: NoteEditorProps) {
  const { t } = useTranslation('notes')
  const queryClient = useQueryClient()
  const id = useId()
  const [draft, setDraft] = useState<Draft>(() => draftOf(note))
  const [conflict, setConflict] = useState<NoteRead | null>(null)
  const parsed = parseTags(draft.tagInput)
  const editing = note !== undefined

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: notesKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  const save = useMutation({
    mutationFn: async (version?: number) => {
      const body = { text: draft.text.trim(), level: draft.level, tags: textOnly?.tags ?? parsed.tags }
      if (note) {
        return unwrap(
          api.PATCH('/api/v1/notes/{note_id}', {
            params: { path: { note_id: note.id } },
            body: { ...(textOnly ? { text: body.text } : body), version: version ?? note.version },
          }),
        )
      }
      return unwrap(api.POST('/api/v1/notes', { body: { ...body, targetType: targetType ?? '', targetId: targetId ?? '', anchor } }))
    },
    onSuccess: async (saved) => {
      setConflict(null)
      if (!editing) setDraft(draftOf())
      await invalidate()
      onSaved?.(saved)
    },
    onError: (error) => {
      const current = conflictCurrent(error)
      if (current) setConflict(current)
    },
  })

  const canSave = Boolean(draft.text.trim() && (editing || (targetId && targetType)) && !parsed.error)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!canSave || save.isPending) return
    save.mutate(conflict ? conflict.version : undefined)
  }

  const takeTheirs = async () => {
    setConflict(null)
    save.reset()
    await invalidate()
    onCancel?.()
  }

  const tagError = parsed.error ? t(`tagErrors.${parsed.error}`) : null
  const otherError = save.error && !conflict ? errorMessage(save.error, t) : null

  return (
    <form className={compact ? 'notes-editor compact' : 'notes-editor'} onSubmit={submit} aria-label={textOnly?.label ?? (editing ? t('editTitle') : t('newTitle'))}>
      <label className={textOnly ? undefined : 'sr-only'} htmlFor={`${id}-text`}>
        {textOnly?.label ?? t('placeholder')}
      </label>
      <Textarea
        id={`${id}-text`}
        placeholder={textOnly ? undefined : t('placeholder')}
        readOnly={save.isPending}
        value={draft.text}
        rows={compact ? 2 : 3}
        autoFocus={autoFocus}
        maxLength={20000}
        onChange={(e) => setDraft((d) => ({ ...d, text: e.target.value }))}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(e)
          if (e.key === 'Escape' && onCancel) onCancel()
        }}
      />
      {!textOnly && <div className="notes-editor-row">
        <div className="field notes-level-field">
          <label htmlFor={`${id}-level`}>{t('level')}</label>
          <Select
            id={`${id}-level`}
            value={draft.level}
            onChange={(e) => setDraft((d) => ({ ...d, level: e.target.value as NoteLevel }))}
            options={NOTE_LEVELS.map((level) => ({ value: level, label: t(`levels.${level}`) }))}
          />
        </div>
        <div className="field notes-tags-field">
          <label htmlFor={`${id}-tags`}>
            {t('tags')} <small className="muted">{t('tagsHint')}</small>
          </label>
          <input
            id={`${id}-tags`}
            className="input"
            value={draft.tagInput}
            autoComplete="off"
            placeholder={t('tagsPlaceholder')}
            aria-invalid={tagError ? true : undefined}
            aria-describedby={tagError ? `${id}-tags-error` : undefined}
            onChange={(e) => setDraft((d) => ({ ...d, tagInput: e.target.value }))}
          />
          {tagError && (
            <span id={`${id}-tags-error`} className="field-error" role="alert">
              {tagError}
            </span>
          )}
        </div>
      </div>}
      {conflict && (
        <div className="notes-conflict" role="alert">
          <p className="notes-conflict-title">{t('conflict.text')}</p>
          <div className="notes-conflict-grid">
            <VersionView title={t('conflict.mine')} text={draft.text} level={draft.level} tags={parsed.tags} />
            <VersionView title={t('conflict.theirs')} text={conflict.text} level={conflict.level} tags={conflict.tags} when={conflict.updatedAt} />
          </div>
          <div className="row wrap">
            <Button type="submit" variant="primary" size="small" busy={save.isPending} disabled={!draft.text.trim() || Boolean(parsed.error)}>
              {t('conflict.keepMine')}
            </Button>
            <Button size="small" variant="ghost" onClick={() => void takeTheirs()}>
              {t('conflict.takeTheirs')}
            </Button>
          </div>
        </div>
      )}
      {otherError && <p className="field-error">{otherError}</p>}
      {!conflict && (
        <div className="row">
          <Button type="submit" size="small" variant={editing || textOnly ? 'primary' : 'default'} busy={save.isPending} disabled={!canSave}>
            {textOnly?.submitLabel ?? (editing ? t('common:actions.save') : t('add'))}
          </Button>
          {onCancel && (
            <Button size="small" variant="ghost" onClick={onCancel}>
              {t('common:actions.cancel')}
            </Button>
          )}
        </div>
      )}
    </form>
  )
}
