/**
 * All notes (`/notes`): filters by person, level, tag and text; each note links to where it is attached.
 * `?note=<id>` scrolls to and highlights one note (entity URL of the `note` type).
 */
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { Page, SidebarSlot } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Dialog, EmptyState, Icon, LoadingLine, Select, StatusChip } from '@/core/ui'
import { NOTE_LEVELS, notesKeys, type NoteLevel, type NoteRead } from './model'
import { NoteCard } from './NoteCard'
import { NoteEditor } from './NoteEditor'
import './notes.css'

const PAGE_SIZE = 50

function useDebounced<T>(value: T, ms = 300): T {
  const [current, setCurrent] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setCurrent(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return current
}

export default function NotesPage() {
  const { t } = useTranslation('notes')
  const { person, personId, persons } = useActivePerson()
  const { isAdmin } = useAuth()
  const [params, setParams] = useSearchParams()
  const creating = params.get('new') === '1'
  const focusId = params.get('note')
  const [scope, setScope] = useState<'person' | 'all'>(() => (focusId ? 'all' : 'person'))
  const [level, setLevel] = useState<NoteLevel | 'all'>('all')
  const [tag, setTag] = useState('')
  const [input, setInput] = useState('')
  const q = useDebounced(input.trim())
  const scopedPerson = scope === 'person' ? personId : null

  useTheaContext({ module: 'notes', screen: 'list', personId: scopedPerson, viewText: t('nav.title') })

  const filters = { person: scopedPerson, level, tag, q }
  const list = useInfiniteQuery({
    queryKey: notesKeys.page(filters),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET('/api/v1/notes', {
          params: {
            query: {
              resolve: true,
              order: 'newest',
              person_id: scopedPerson ?? undefined,
              level: level === 'all' ? undefined : level,
              tag: tag || undefined,
              q: q || undefined,
              limit: PAGE_SIZE,
              offset: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, p) => sum + (Array.isArray(p.items) ? p.items.length : 0), 0)
      return typeof last.total === 'number' && loaded < last.total ? loaded : undefined
    },
  })
  const counts = useQuery({
    queryKey: notesKeys.counts(scopedPerson),
    queryFn: () => unwrap(api.GET('/api/v1/notes/counts', { params: { query: { person_id: scopedPerson ?? undefined } } })),
  })
  const tags = useQuery({
    queryKey: notesKeys.tags(scopedPerson),
    queryFn: () => unwrap(api.GET('/api/v1/notes/tags', { params: { query: { person_id: scopedPerson ?? undefined } } })),
  })

  const notes: NoteRead[] = useMemo(
    () => (list.data?.pages ?? []).flatMap((p) => (Array.isArray(p.items) ? p.items : [])),
    [list.data],
  )
  const total = list.data?.pages[0]?.total ?? 0
  const tagOptions = Array.isArray(tags.data) ? tags.data : []
  const count = (key: 'total' | NoteLevel): number | undefined => {
    const value = (counts.data as Record<string, unknown> | undefined)?.[key]
    return typeof value === 'number' ? value : undefined
  }
  const personOf = (id: string | null) => persons.find((p) => p.id === id)

  useEffect(() => {
    if (!focusId || !notes.some((n) => n.id === focusId)) return
    document.getElementById(`note-${focusId}`)?.scrollIntoView?.({ block: 'center' })
  }, [focusId, notes])

  const filtered = level !== 'all' || Boolean(tag) || Boolean(q)
  const setCreating = (open: boolean) => setParams((previous) => {
    const next = new URLSearchParams(previous)
    if (open) next.set('new', '1')
    else next.delete('new')
    return next
  }, { replace: true })

  return (
    <Page title={t('nav.title')} actions={person?.canWrite ? (
      <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>{t('newTitle')}</Button>
    ) : undefined}>
      <SidebarSlot>
        <div className="nav-section">{t('scope')}</div>
        <div className="seg notes-scope" role="group" aria-label={t('scope')}>
          <button type="button" aria-pressed={scope === 'person'} disabled={!person} onClick={() => setScope('person')}>
            {person?.displayName ?? t('activePerson')}
          </button>
          <button type="button" aria-pressed={scope === 'all'} onClick={() => setScope('all')}>
            {t('allPersons')}
          </button>
        </div>
      </SidebarSlot>
      <div className="toolbar notes-toolbar">
        <div className="row wrap" role="group" aria-label={t('level')}>
          <StatusChip tone="all" pressed={level === 'all'} count={count('total')} onClick={() => setLevel('all')}>
            {t('allLevels')}
          </StatusChip>
          {NOTE_LEVELS.map((l) => (
            <StatusChip key={l} pressed={level === l} count={count(l)} onClick={() => setLevel(l)}>
              {t(`levels.${l}`)}
            </StatusChip>
          ))}
        </div>
        <div className="row wrap">
          <Select
            aria-label={t('tagFilter')}
            value={tag}
            onChange={(e) => setTag(e.target.value)}
            placeholder={t('allTags')}
            options={tagOptions.map((x) => ({ value: x.tag, label: `${x.tag} (${x.count})` }))}
          />
          <label className="search">
            <Icon name="search" />
            <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
          </label>
        </div>
      </div>
      {list.isPending && <LoadingLine label={t('common:state.loading')} />}
      {list.error && <EmptyState error icon="alert" title={errorMessage(list.error, t)} />}
      {list.data && notes.length === 0 && (
        <EmptyState icon="note" title={filtered ? t('noMatch') : t('empty.title')} text={filtered ? undefined : t('pageEmpty')} />
      )}
      {notes.length > 0 && (
        <>
          <p className="tiny muted">{t('shown', { count: notes.length, total })}</p>
          <ul className="notes-list notes-page-list">
            {notes.map((note) => {
              const owner = personOf(note.personId)
              return (
                <NoteCard
                  key={note.id}
                  note={note}
                  showTarget
                  highlighted={note.id === focusId}
                  person={scope === 'all' && owner ? owner : null}
                  canWrite={owner ? owner.canWrite : note.personId === null && isAdmin}
                />
              )
            })}
          </ul>
          {list.hasNextPage && (
            <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
              {t('more')}
            </Button>
          )}
        </>
      )}
      {person?.canWrite && <Dialog open={creating} title={t('personNoteTitle', { person: person.displayName })} onClose={() => setCreating(false)}>
        <p className="muted small">{t('personNoteHint')}</p>
        <NoteEditor key={person.id} targetType="person" targetId={person.id} onCancel={() => setCreating(false)} autoFocus onSaved={() => {
          setScope('person')
          setLevel('all')
          setTag('')
          setInput('')
          setCreating(false)
        }} />
      </Dialog>}
      {creating && !person?.canWrite && <EmptyState compact icon="note" title={t('noWritablePerson')} />}
    </Page>
  )
}
