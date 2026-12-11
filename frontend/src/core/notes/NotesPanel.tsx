/**
 * Notes for any entity `(targetType, targetId)` – right sidebar tab "Notizen".
 *
 * Stable public API for all modules (owned by agent A). Props stay backwards compatible:
 * `targetType`, `targetId`, `anchor?`, `canWrite?`, `compact?`; added: `onAnchorClick?`.
 * Levels (Info · Interessant · Auffällig), tags, anchors and a version-based conflict check (409).
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap } from '@/core/api'
import { EmptyState, LoadingLine, Select, StatusChip } from '@/core/ui'
import { NOTE_LEVELS, notesKeys, type NoteLevel } from './model'
import { NoteCard } from './NoteCard'
import { NoteEditor } from './NoteEditor'
import './notes.css'

export { notesKeys } from './model'

export interface NotesPanelProps {
  /** Entity type as registered in the backend (`EntityType.name`, e.g. `document`, `observation`, `allergy`). */
  targetType: string
  targetId: string
  /** Optional anchor stored with new notes (e.g. `{ slice: 12, x: 0.4, y: 0.6 }` in the imaging viewer). */
  anchor?: Record<string, unknown> | null
  canWrite?: boolean
  compact?: boolean
  /** Called when the user clicks the anchor label of a note (e.g. jump to page / slice). */
  onAnchorClick?: (anchor: Record<string, unknown>) => void
}

const FILTER_THRESHOLD = 5

export function NotesPanel(props: NotesPanelProps) {
  // A draft belongs to its original target. Switching a selected record (or person)
  // must never carry an unsaved draft or filters into another medical record.
  return <TargetNotesPanel key={`${props.targetType}:${props.targetId}`} {...props} />
}

function TargetNotesPanel({ targetType, targetId, anchor = null, canWrite = true, compact = false, onAnchorClick }: NotesPanelProps) {
  const { t } = useTranslation('notes')
  const [level, setLevel] = useState<NoteLevel | 'all'>('all')
  const [tag, setTag] = useState('')

  const notes = useQuery({
    queryKey: notesKeys.target(targetType, targetId),
    queryFn: () => unwrap(api.GET('/api/v1/notes', { params: { query: { target_type: targetType, target_id: targetId } } })),
  })
  const items = useMemo(() => (Array.isArray(notes.data?.items) ? notes.data.items : []), [notes.data])
  const allTags = useMemo(() => [...new Set(items.flatMap((n) => n.tags ?? []))].sort((a, b) => a.localeCompare(b)), [items])
  const showFilters = items.length > FILTER_THRESHOLD
  const visible = items.filter(
    (n) => (level === 'all' || n.level === level) && (!tag || (n.tags ?? []).some((x) => x.toLocaleLowerCase() === tag.toLocaleLowerCase())),
  )

  return (
    <div className={compact ? 'notes-panel compact' : 'notes-panel'}>
      {notes.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
      {notes.isError ? <EmptyState compact error icon="note" title={t('loadError')} text={errorMessage(notes.error, t)} /> : null}
      {showFilters && (
        <div className="notes-filters" role="group" aria-label={t('filters')}>
          <div className="row wrap">
            <StatusChip tone="all" pressed={level === 'all'} count={items.length} onClick={() => setLevel('all')}>
              {t('allLevels')}
            </StatusChip>
            {NOTE_LEVELS.map((l) => (
              <StatusChip key={l} pressed={level === l} count={items.filter((n) => n.level === l).length} onClick={() => setLevel(l)}>
                {t(`levels.${l}`)}
              </StatusChip>
            ))}
          </div>
          {allTags.length > 0 && (
            <Select
              aria-label={t('tagFilter')}
              value={tag}
              onChange={(e) => setTag(e.target.value)}
              placeholder={t('allTags')}
              options={allTags.map((x) => ({ value: x, label: x }))}
            />
          )}
        </div>
      )}
      {notes.data && items.length === 0 ? (
        <EmptyState compact={compact} icon="note" title={t('empty.title')} text={canWrite ? t('empty.text') : undefined} />
      ) : null}
      {items.length > 0 && visible.length === 0 ? <p className="muted small">{t('noMatch')}</p> : null}
      {visible.length > 0 ? (
        <ul className="notes-list">
          {visible.map((note) => (
            <NoteCard key={note.id} note={note} canWrite={canWrite} onAnchorClick={onAnchorClick} />
          ))}
        </ul>
      ) : null}
      {canWrite ? <NoteEditor targetType={targetType} targetId={targetId} anchor={anchor} compact={compact} /> : null}
    </div>
  )
}
