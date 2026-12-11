/**
 * Examinations of the active person (docs/design.md §3 "Liste + Detail"): kind chips + search, table,
 * right sidebar Details · Quelle · Notizen. The assessment is shown verbatim; no evaluation, no image reading.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { BodyFilter, useBodyFilter } from '@/core/body/BodyFilter'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext, useTheaReader } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, Icon, KeyValue, LoadingLine, PersonBadge, StatusChip, Table, useToast } from '@/core/ui'
import { deleteProcedure, KINDS, listProcedures, procedureKeys, type Procedure, type ProcedureKind } from './api'
import { HearingStart } from './hearing/HearingStart'
import { ProcedureForm } from './ProcedureForm'
import { ProcedureSources } from './ProcedureSources'
import './procedures.css'

type Mode = 'view' | 'create' | 'edit'

function ProcedureDetails({
  procedure,
  canWrite,
  onEdit,
  onDelete,
}: {
  procedure: Procedure
  canWrite: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation('procedures')
  return (
    <div className="stack">
      <div className="row proc-detail-head">
        <h3>{procedure.title}</h3>
        <Badge tone="neutral">{t(`kind.${procedure.kind}`)}</Badge>
      </div>
      <KeyValue
        items={[
          [t('fields.performedOn'), formatDate(procedure.performedOn)],
          [t('fields.bodyRegion'), procedure.bodyRegion],
          [t('fields.provider'), procedure.providerName ?? procedure.providerText],
          [t('fields.indication'), procedure.indication],
          [t('fields.note'), procedure.note],
          [t('fields.origin'), t(`origin.${procedure.origin}`, { defaultValue: procedure.origin })],
        ]}
      />
      <div className="stack proc-findings-block">
        <h4 className="eyebrow">{t('fields.findingsSummary')}</h4>
        {procedure.findingsSummary ? (
          <blockquote className="proc-findings">{procedure.findingsSummary}</blockquote>
        ) : (
          <p className="muted small">{t('noSummary')}</p>
        )}
      </div>
      <div className="row wrap">
        {procedure.hearingAvailable && (
          <Link className="btn" to={`/procedures/${procedure.id}/hearing`}>
            <Icon name="activity" /> {t('hearing.open')}
          </Link>
        )}
        {canWrite && (
          <>
            <Button icon="pencil" onClick={onEdit}>
              {t('common:actions.edit')}
            </Button>
            <Button variant="danger" icon="trash" onClick={onDelete}>
              {t('common:actions.delete')}
            </Button>
          </>
        )}
      </div>
    </div>
  )
}

export default function ProceduresPage() {
  const { t } = useTranslation('procedures')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const canWrite = person?.canWrite ?? false
  const { procedureId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [selectedId, setSelectedId] = useState<string | null>(procedureId ?? null)
  // `?new=1` opens the form, `?new=hearing` the hearing test (the body page offers it at the ear).
  const [mode, setMode] = useState<Mode>(searchParams.get('new') === '1' || searchParams.get('new') === 'hearing' ? 'create' : 'view')
  const [createHearing, setCreateHearing] = useState(searchParams.get('new') === 'hearing')
  const [tab, setTab] = useState('details')
  const [kindFilter, setKindFilter] = useState<ProcedureKind | 'all'>('all')
  const [query, setQuery] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const body = useBodyFilter('procedure', personId)

  useEffect(() => {
    if (procedureId) setSelectedId(procedureId)
  }, [procedureId])
  useEffect(() => {
    const wanted = searchParams.get('new')
    if (wanted === '1' || wanted === 'hearing') {
      openContext()
      setCreateHearing(wanted === 'hearing')
      setMode('create')
      setTab('details')
    }
  }, [searchParams, openContext])

  const procedures = useQuery({
    queryKey: procedureKeys.list(personId ?? ''),
    queryFn: () => listProcedures(personId!),
    enabled: personId !== null,
  })
  const all = useMemo(() => procedures.data?.items ?? [], [procedures.data])
  const selected = all.find((p) => p.id === selectedId) ?? null
  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    return all.filter(
      (p) =>
        (kindFilter === 'all' || p.kind === kindFilter) &&
        body.matches(p.id) &&
        (!needle ||
          p.title.toLocaleLowerCase().includes(needle) ||
          (p.bodyRegion ?? '').toLocaleLowerCase().includes(needle) ||
          (p.findingsSummary ?? '').toLocaleLowerCase().includes(needle)),
    )
  }, [all, kindFilter, query, body])

  useTheaContext({
    module: 'procedures',
    screen: selected ? 'detail' : 'list',
    personId,
    entities: filtered.slice(0, 50).map((p) => ({ type: 'procedure', id: p.id, label: p.title })),
    selection: selected ? { type: 'procedure', id: selected.id, label: selected.title } : null,
    viewText: selected ? `${t('nav.title')} › ${selected.title}` : t('nav.title'),
  })
  // Asked to read a hearing test's values, Thea opens its photo and values side by side and the reading starts there.
  const navigate = useNavigate()
  const readable = selected && selected.hearingAvailable && selected.reports.length > 0 && canWrite ? selected : null
  useTheaReader(
    { type: 'procedure', id: readable?.id ?? '' },
    readable
      ? {
          label: t('hearing.photos.number', { n: 1 }),
          start: async () => {
            navigate(`/procedures/${readable.id}/hearing?lesen=1`)
            return true
          },
        }
      : null,
  )

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteProcedure(id),
    onSuccess: async () => {
      setConfirmDelete(false)
      setSelectedId(null)
      setMode('view')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: procedureKeys.all }),
        queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['timeline'] }),
        queryClient.invalidateQueries({ queryKey: ['thea'] }),
      ])
      toast(t('common:state.deleted'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  const startCreate = () => {
    openContext()
    setSelectedId(null)
    setCreateHearing(false)
    setMode('create')
    setTab('details')
  }
  const closeForm = () => {
    setMode('view')
    setCreateHearing(false)
    if (searchParams.get('new')) {
      searchParams.delete('new')
      setSearchParams(searchParams, { replace: true })
    }
  }
  const countKind = (k: ProcedureKind) => all.filter((p) => p.kind === k).length

  const details =
    mode === 'create' && createHearing ? (
      <HearingStart key="new-hearing" personId={person.id} personName={person.displayName} personColor={person.color} onCancel={closeForm} />
    ) : mode === 'create' || (mode === 'edit' && selected) ? (
      <ProcedureForm
        key={mode === 'edit' ? selected?.id : 'new'}
        personId={person.id}
        personName={person.displayName}
        personColor={person.color}
        procedure={mode === 'edit' ? selected : null}
        onSaved={(saved) => {
          setSelectedId(saved.id)
          closeForm()
        }}
        onCancel={closeForm}
      />
    ) : selected ? (
      <ProcedureDetails
        procedure={selected}
        canWrite={canWrite}
        onEdit={() => setMode('edit')}
        onDelete={() => setConfirmDelete(true)}
      />
    ) : (
      <div className="stack">
        <p className="muted small">{t('noSelection')}</p>
        {canWrite && (
          <Button icon="plus" onClick={() => startCreate()}>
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
            <Button variant="primary" icon="plus" onClick={() => startCreate()}>
              {t('new')}
            </Button>
          )}
        </>
      }
    >
      {procedures.isPending ? (
        <LoadingLine label={t('loading')} />
      ) : procedures.isError ? (
        <EmptyState error icon="alert" title={t('loadError')} text={errorMessage(procedures.error, t)} />
      ) : all.length === 0 ? (
        <EmptyState
          icon="scan"
          title={t('empty.title')}
          text={t('empty.text')}
          action={
            canWrite ? (
              <Button variant="primary" icon="plus" onClick={() => startCreate()}>
                {t('empty.action')}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <>
          <div className="toolbar">
            <div className="row wrap proc-chips" role="group" aria-label={t('fields.kind')}>
              <StatusChip tone="all" pressed={kindFilter === 'all'} count={all.length} onClick={() => setKindFilter('all')}>
                {t('all')}
              </StatusChip>
              {KINDS.filter((k) => countKind(k) > 0).map((k) => (
                <StatusChip key={k} pressed={kindFilter === k} count={countKind(k)} onClick={() => setKindFilter(k)}>
                  {t(`kind.${k}`)}
                </StatusChip>
              ))}
            </div>
            <BodyFilter filter={body} />
            <label className="search">
              <Icon name="search" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
            </label>
          </div>
          <Table<Procedure>
            caption={t('title')}
            rows={filtered}
            rowKey={(p) => p.id}
            selectedKey={selectedId}
            onRowClick={(p) => {
              openContext()
              setSelectedId(p.id)
              setMode('view')
            }}
            empty={body.empty ?? <EmptyState compact icon="filter" title={t('empty.filtered')} />}
            columns={[
              { key: 'performedOn', header: t('fields.performedOn'), className: 'proc-date', render: (p) => formatDate(p.performedOn) },
              { key: 'title', header: t('fields.title'), render: (p) => <strong>{p.title}</strong> },
              { key: 'kind', header: t('fields.kind'), render: (p) => t(`kind.${p.kind}`) },
              { key: 'bodyRegion', header: t('fields.bodyRegion'), render: (p) => p.bodyRegion ?? '–' },
              { key: 'provider', header: t('fields.provider'), render: (p) => p.providerName ?? p.providerText ?? '–' },
              {
                key: 'links',
                header: <span className="sr-only">{t('source.title')}</span>,
                render: (p) => (
                  <span className="row proc-row-icons">
                    {p.reports.length > 0 && <Icon name="document" aria-label={t('source.title')} />}
                    {p.imagingStudies.length > 0 && <Icon name="image" aria-label={t('imaging.title')} />}
                  </span>
                ),
              },
            ]}
          />
        </>
      )}
      <ContextPanel
        initiallyOpen={false}
        selectionKey={mode !== 'view' ? `${mode}:${createHearing ? 'hearing' : selected?.id ?? 'new'}` : selected?.id ?? null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', content: details },
          {
            id: 'source',
            content: selected ? (
              <ProcedureSources procedure={selected} canWrite={canWrite} />
            ) : (
              <p className="muted small">{t('source.selectFirst')}</p>
            ),
          },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel key={selected.id} targetType="procedure" targetId={selected.id} canWrite={canWrite} />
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
        <p>{t('delete.text', { name: selected?.title ?? '' })}</p>
      </Dialog>
    </Page>
  )
}
