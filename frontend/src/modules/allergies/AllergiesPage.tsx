/**
 * Allergies of the active person (docs/design.md §3 "Liste + Detail"): status/category chips + search, table,
 * right sidebar Details · Quelle · Notizen. Values as recorded; no evaluation, no cross-reactions.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, Icon, KeyValue, LoadingLine, PersonBadge, StatusChip, Table, useToast } from '@/core/ui'
import { AllergyForm } from './AllergyForm'
import {
  addSource,
  allergyKeys,
  CATEGORIES,
  deleteAllergy,
  formatPartial,
  listAllergies,
  removeSource,
  type Allergy,
  type AllergyCategory,
  type AllergyStatus,
} from './api'
import { SourceDocuments } from './SourceDocuments'
import './allergies.css'

type Mode = 'view' | 'create' | 'edit'

function AllergyDetails({
  allergy,
  canWrite,
  onEdit,
  onDelete,
}: {
  allergy: Allergy
  canWrite: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const { t, i18n } = useTranslation('allergies')
  return (
    <div className="stack">
      <div className="row alg-detail-head">
        <h3>{allergy.substance}</h3>
        <Badge tone="neutral">{t(`status.${allergy.status}`)}</Badge>
      </div>
      <KeyValue
        items={[
          [t('fields.category'), t(`category.${allergy.category}`)],
          [t('fields.reaction'), allergy.reaction],
          [t('fields.severity'), allergy.severity],
          [t('fields.verification'), t(`verification.${allergy.verification}`)],
          [t('fields.since'), allergy.since ? formatPartial(allergy.since, i18n.language) : null],
          [t('fields.recordedOn'), allergy.recordedOn ? formatDate(allergy.recordedOn) : null],
          [t('fields.provider'), allergy.providerName ?? allergy.providerText],
          [t('fields.note'), allergy.note],
          [t('fields.origin'), t(`origin.${allergy.origin}`, { defaultValue: allergy.origin })],
        ]}
      />
      {canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          <Button variant="danger" icon="trash" onClick={onDelete}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
    </div>
  )
}

export default function AllergiesPage() {
  const { t } = useTranslation('allergies')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const canWrite = person?.canWrite ?? false
  const { allergyId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [selectedId, setSelectedId] = useState<string | null>(allergyId ?? null)
  const [mode, setMode] = useState<Mode>(searchParams.get('new') === '1' ? 'create' : 'view')
  const [tab, setTab] = useState('details')
  const [statusFilter, setStatusFilter] = useState<AllergyStatus | 'all'>('all')
  const [categoryFilter, setCategoryFilter] = useState<AllergyCategory | 'all'>('all')
  const [query, setQuery] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    if (allergyId) setSelectedId(allergyId)
  }, [allergyId])
  useEffect(() => {
    if (searchParams.get('new') === '1') {
      setMode('create')
      setTab('details')
    }
  }, [searchParams])

  const allergies = useQuery({
    queryKey: allergyKeys.list(personId ?? ''),
    queryFn: () => listAllergies(personId!),
    enabled: personId !== null,
  })
  const all = useMemo(() => allergies.data?.items ?? [], [allergies.data])
  const selected = all.find((a) => a.id === selectedId) ?? null

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    return all.filter(
      (a) =>
        (statusFilter === 'all' || a.status === statusFilter) &&
        (categoryFilter === 'all' || a.category === categoryFilter) &&
        (!needle ||
          a.substance.toLocaleLowerCase().includes(needle) ||
          (a.reaction ?? '').toLocaleLowerCase().includes(needle)),
    )
  }, [all, statusFilter, categoryFilter, query])

  useTheaContext({
    module: 'allergies',
    screen: selected ? 'detail' : 'list',
    personId,
    entities: filtered.slice(0, 50).map((a) => ({ type: 'allergy', id: a.id, label: a.substance })),
    selection: selected ? { type: 'allergy', id: selected.id, label: selected.substance } : null,
    viewText: selected ? `${t('nav.title')} › ${selected.substance}` : t('nav.title'),
  })

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: allergyKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const linkMutation = useMutation({
    mutationFn: ({ documentId, unlink }: { documentId: string; unlink: boolean }) =>
      unlink ? removeSource(selected!.id, documentId) : addSource(selected!.id, documentId),
    onSuccess: invalidate,
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteAllergy(id),
    onSuccess: async () => {
      setConfirmDelete(false)
      setSelectedId(null)
      setMode('view')
      await invalidate()
      toast(t('common:state.deleted'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  const startCreate = () => {
    openContext()
    setSelectedId(null)
    setMode('create')
    setTab('details')
  }
  const closeForm = () => {
    setMode('view')
    if (searchParams.get('new')) {
      searchParams.delete('new')
      setSearchParams(searchParams, { replace: true })
    }
  }
  const countStatus = (s: AllergyStatus) => all.filter((a) => a.status === s).length
  const countCategory = (c: AllergyCategory) => all.filter((a) => a.category === c).length

  const details =
    mode === 'create' || (mode === 'edit' && selected) ? (
      <AllergyForm
        key={mode === 'edit' ? selected?.id : 'new'}
        personId={person.id}
        personName={person.displayName}
        personColor={person.color}
        allergy={mode === 'edit' ? selected : null}
        onSaved={(saved) => {
          setSelectedId(saved.id)
          closeForm()
        }}
        onCancel={closeForm}
      />
    ) : selected ? (
      <AllergyDetails
        allergy={selected}
        canWrite={canWrite}
        onEdit={() => setMode('edit')}
        onDelete={() => setConfirmDelete(true)}
      />
    ) : (
      <div className="stack">
        <p className="muted small">{t('noSelection')}</p>
        {canWrite && (
          <Button icon="plus" onClick={startCreate}>
            {t('empty.action')}
          </Button>
        )}
      </div>
    )

  return (
    <Page
      title={t('title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {canWrite && (
            <Button variant="primary" icon="plus" onClick={startCreate}>
              {t('new')}
            </Button>
          )}
        </>
      }
    >
      {allergies.isPending ? (
        <LoadingLine label={t('loading')} />
      ) : allergies.isError ? (
        <EmptyState error icon="alert" title={t('loadError')} text={errorMessage(allergies.error, t)} />
      ) : all.length === 0 ? (
        <EmptyState
          icon="clipboard"
          title={t('empty.title')}
          text={t('empty.text')}
          action={
            canWrite ? (
              <Button variant="primary" icon="plus" onClick={startCreate}>
                {t('empty.action')}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <>
          <div className="toolbar">
            <div className="row wrap alg-chips" role="group" aria-label={t('fields.status')}>
              <StatusChip tone="all" pressed={statusFilter === 'all'} count={all.length} onClick={() => setStatusFilter('all')}>
                {t('all')}
              </StatusChip>
              {(['active', 'inactive'] as AllergyStatus[]).map((s) => (
                <StatusChip key={s} pressed={statusFilter === s} count={countStatus(s)} onClick={() => setStatusFilter(s)}>
                  {t(`status.${s}`)}
                </StatusChip>
              ))}
              <span className="sep" aria-hidden="true" />
              {CATEGORIES.filter((c) => countCategory(c) > 0).map((c) => (
                <StatusChip
                  key={c}
                  pressed={categoryFilter === c}
                  count={countCategory(c)}
                  onClick={() => setCategoryFilter(categoryFilter === c ? 'all' : c)}
                >
                  {t(`category.${c}`)}
                </StatusChip>
              ))}
            </div>
            <label className="search">
              <Icon name="search" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
            </label>
          </div>
          <Table<Allergy>
            caption={t('title')}
            rows={filtered}
            rowKey={(a) => a.id}
            selectedKey={selectedId}
            onRowClick={(a) => {
              openContext()
              setSelectedId(a.id)
              setMode('view')
            }}
            empty={<EmptyState compact icon="filter" title={t('empty.filtered')} />}
            columns={[
              { key: 'substance', header: t('fields.substance'), render: (a) => <strong>{a.substance}</strong> },
              { key: 'category', header: t('fields.category'), render: (a) => t(`category.${a.category}`) },
              { key: 'reaction', header: t('fields.reaction'), render: (a) => a.reaction ?? '–' },
              { key: 'severity', header: t('fields.severity'), render: (a) => a.severity ?? '–' },
              {
                key: 'verification',
                header: t('fields.verification'),
                render: (a) => (
                  <Badge tone="neutral">{t(`verification.${a.verification}`)}</Badge>
                ),
              },
              {
                key: 'status',
                header: t('fields.status'),
                render: (a) => <span className={a.status === 'active' ? '' : 'muted'}>{t(`status.${a.status}`)}</span>,
              },
            ]}
          />
        </>
      )}
      <ContextPanel
        initiallyOpen={false}
        selectionKey={mode !== 'view' ? `${mode}:${selected?.id ?? 'new'}` : selected?.id ?? null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', content: details },
          {
            id: 'source',
            content: selected ? (
              <SourceDocuments
                personId={person.id}
                linked={selected.sources}
                canWrite={canWrite}
                busy={linkMutation.isPending}
                onLink={(documentId) => linkMutation.mutate({ documentId, unlink: false })}
                onUnlink={(documentId) => linkMutation.mutate({ documentId, unlink: true })}
              />
            ) : (
              <p className="muted small">{t('source.selectFirst')}</p>
            ),
          },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel key={selected.id} targetType="allergy" targetId={selected.id} canWrite={canWrite} />
            ) : (
              <p className="muted small">{t('notes.selectFirst')}</p>
            ),
          },
        ]}
      />
      <Dialog
        open={confirmDelete && selected !== null}
        title={t('delete.title')}
        onClose={() => setConfirmDelete(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={deleteMutation.isPending} onClick={() => selected && deleteMutation.mutate(selected.id)}>
              {t('delete.confirm')}
            </Button>
          </>
        }
      >
        <p>{t('delete.text', { name: selected?.substance ?? '' })}</p>
      </Dialog>
    </Page>
  )
}
