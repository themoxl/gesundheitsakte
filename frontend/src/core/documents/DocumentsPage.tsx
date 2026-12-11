/**
 * Documents (docs/design.md §3 "Liste + Detail"): active person or all persons, filters (kind, year, provider,
 * text state, search), quick drag & drop upload + upload dialog with details, thumbnails, details on the right,
 * "Öffnen" -> /documents/:id. Polls while documents are being processed.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { BodyFilter, useBodyFilter } from '@/core/body/BodyFilter'
import { formatDate } from '@/core/format'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import {
  Button,
  EmptyState,
  FileDrop,
  Icon,
  LoadingLine,
  PersonBadge,
  personColorVar,
  Select,
  StatusChip,
  Table,
  useToast,
} from '@/core/ui'
import {
  ACCEPT,
  DOCUMENT_KINDS,
  documentKeys,
  EMPTY_FILTERS,
  isProcessing,
  listQuery,
  thumbUrl,
  UPLOAD_KINDS,
  useFacets,
  type DocumentRead,
  type ListFilters,
  type TextState,
  type UploadKind,
} from './api'
import { DocumentDetails, DocumentTextPanel, StatusBadge } from './DocumentPanels'
import { DocumentNotesTab } from './DocumentSummary'
import { UploadDialog, useUploader } from './UploadDialog'
import './documents.css'

function Thumb({ doc }: { doc: DocumentRead }) {
  if (doc.status !== 'ready' || doc.pageCount < 1) return <span className="doc-thumb-cell is-empty" aria-hidden="true" />
  return (
    <span className="doc-thumb-cell">
      <img src={thumbUrl(doc.id, 1, 96)} alt="" loading="lazy" />
    </span>
  )
}

export default function DocumentsPage() {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const { person, personId, persons } = useActivePerson()
  const [family, setFamily] = useState(false)
  const [filters, setFilters] = useState<ListFilters>(EMPTY_FILTERS)
  const [uploadKind, setUploadKind] = useState<UploadKind>('auto')
  const [dialog, setDialog] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const { upload, busy } = useUploader()
  const scopeId = family ? null : personId

  const query = useQuery({
    queryKey: documentKeys.list(scopeId, { ...filters, family }),
    queryFn: () => unwrap(api.GET('/api/v1/documents', { params: { query: listQuery(scopeId, filters) } })),
    enabled: family || personId !== null,
    refetchInterval: (state) => (state.state.data?.items?.some(isProcessing) ? 2000 : false),
  })
  const facets = useFacets(scopeId, family || personId !== null)
  // The body filter belongs to one person; the family view lists all documents.
  const body = useBodyFilter('document', family ? null : personId)
  const rows = useMemo(() => (query.data?.items ?? []).filter((d) => family || body.matches(d.id)), [query.data, family, body])
  const current = rows.find((d) => d.id === selected) ?? null
  const personById = useMemo(() => new Map(persons.map((p) => [p.id, p])), [persons])
  const canWriteDoc = (doc: DocumentRead | null) => Boolean(doc && personById.get(doc.personId)?.canWrite)
  const canWrite = person?.canWrite ?? false
  const anyWritable = persons.some((p) => p.canWrite)
  const kindCounts = new Map((facets.data?.kinds ?? []).map((k) => [k.value, k.count]))
  const filtered = filters.kind !== 'all' || filters.year !== '' || filters.providerId !== '' || filters.text !== 'all' || filters.q !== ''

  useTheaContext({
    module: 'documents',
    screen: 'list',
    personId: scopeId,
    entities: family ? [] : rows.slice(0, 50).map((d) => ({ type: 'document', id: d.id, label: d.title })),
    selection: current && !family ? { type: 'document', id: current.id, label: current.title } : null,
    viewText: family ? `${t('nav.title')} › ${t('scope.family')}` : t('nav.title'),
  })

  const reprocess = useMutation({
    mutationFn: () =>
      unwrap(api.POST('/api/v1/documents/reprocess-batch', { params: { query: { person_id: scopeId ?? undefined } } })),
    onSuccess: async (result) => {
      toast(t('batch.queued', { count: result?.queued ?? 0 }))
      await queryClient.invalidateQueries({ queryKey: documentKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })

  const set = <K extends keyof ListFilters>(key: K, value: ListFilters[K]) => setFilters((f) => ({ ...f, [key]: value }))

  const onQuickFiles = async (files: File[]) => {
    if (!personId) return
    const ids = await upload(files, { personId, kind: uploadKind })
    if (files.length === 1 && ids[0]) setSelected(ids[0])
  }

  if (!personId && !family) {
    return (
      <Page title={t('nav.title')}>
        <EmptyState icon="users" title={t('noPerson')} action={<Link className="btn primary" to="/persons">{t('managePersons')}</Link>} />
      </Page>
    )
  }

  const scopeSwitch = (
    <div className="seg" role="group" aria-label={t('scope.label')}>
      <button type="button" aria-pressed={!family} onClick={() => setFamily(false)} disabled={!personId}>
        {person?.displayName ?? t('scope.person')}
      </button>
      <button type="button" aria-pressed={family} onClick={() => setFamily(true)}>
        {t('scope.family')}
      </button>
    </div>
  )

  const textChips: Array<[TextState, string]> = [
    ['all', t('filters.textAll')],
    ['missing', t('filters.textMissing')],
    ['error', t('filters.textError')],
  ]

  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          {scopeSwitch}
          {!family && person && <PersonBadge name={person.displayName} color={person.color} />}
        </>
      }
    >
      <SidebarSlot>
        <div className="nav-section">{t('filters.title')}</div>
        <div className="doc-filters stack">
          <label className="field">
            <span className="field-label">{t('filters.year')}</span>
            <Select
              aria-label={t('filters.year')}
              value={filters.year}
              onChange={(e) => set('year', e.target.value)}
              placeholder={t('filters.allYears')}
              options={(facets.data?.years ?? []).map((y) => ({ value: y.value, label: `${y.label || y.value} (${y.count})` }))}
            />
          </label>
          <label className="field">
            <span className="field-label">{t('filters.provider')}</span>
            <Select
              aria-label={t('filters.provider')}
              value={filters.providerId}
              onChange={(e) => set('providerId', e.target.value)}
              placeholder={t('filters.allProviders')}
              options={(facets.data?.providers ?? []).map((p) => ({ value: p.value, label: `${p.label} (${p.count})` }))}
            />
          </label>
          <div className="field">
            <span className="field-label">{t('filters.textState')}</span>
            <div className="row wrap" role="group" aria-label={t('filters.textState')}>
              {textChips.map(([value, label]) => (
                <StatusChip key={value} tone={value === 'all' ? 'all' : 'info'} pressed={filters.text === value} onClick={() => set('text', value)}>
                  {label}
                </StatusChip>
              ))}
            </div>
          </div>
          {filtered && (
            <Button variant="ghost" size="small" icon="x" onClick={() => setFilters(EMPTY_FILTERS)}>
              {t('filters.reset')}
            </Button>
          )}
        </div>
      </SidebarSlot>

      {!family && canWrite && (
        <div className="doc-upload">
          <FileDrop onFiles={onQuickFiles} accept={ACCEPT} disabled={busy > 0} label={busy > 0 ? t('upload.busy', { count: busy }) : undefined} />
          <div className="doc-upload-side stack">
            <div className="field doc-upload-kind">
              <label htmlFor="upload-kind">{t('upload.kind')}</label>
              <Select id="upload-kind" value={uploadKind} onChange={(e) => setUploadKind(e.target.value as UploadKind)} options={UPLOAD_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))} />
            </div>
            <Button icon="upload" onClick={() => setDialog(true)}>
              {t('upload.withDetails')}
            </Button>
          </div>
        </div>
      )}

      <div className="toolbar">
        <div className="row wrap" role="group" aria-label={t('fields.kind')}>
          <StatusChip tone="all" pressed={filters.kind === 'all'} count={facets.data?.total} onClick={() => set('kind', 'all')}>
            {t('allKinds')}
          </StatusChip>
          {DOCUMENT_KINDS.filter((k) => kindCounts.has(k) || filters.kind === k).map((k) => (
            <StatusChip key={k} pressed={filters.kind === k} count={kindCounts.get(k) ?? 0} onClick={() => set('kind', k)}>
              {t(`kinds.${k}`)}
            </StatusChip>
          ))}
        </div>
        {!family && <BodyFilter filter={body} />}
        <div className="row wrap">
          {family && anyWritable && (
            <Button icon="upload" onClick={() => setDialog(true)}>
              {t('upload.withDetails')}
            </Button>
          )}
          {(family ? anyWritable : canWrite) && (
            <Button variant="ghost" icon="refresh" busy={reprocess.isPending} title={t('batch.hint')} onClick={() => reprocess.mutate()}>
              {t('batch.action')}
            </Button>
          )}
          <label className="search">
            <Icon name="search" />
            <input value={filters.q} onChange={(e) => set('q', e.target.value)} placeholder={t('search')} aria-label={t('search')} />
          </label>
        </div>
      </div>

      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState error icon="alert" title={errorMessage(query.error, t)} />}
      {query.data && (
        <Table
          rows={rows}
          rowKey={(d) => d.id}
          selectedKey={selected}
          onRowClick={(d) => setSelected(d.id)}
          caption={t('nav.title')}
          empty={(!family && body.empty) || <EmptyState icon="document" title={filtered ? t('noResults') : t('empty')} text={canWrite && !family ? t('emptyText') : undefined} />}
          columns={[
            { key: 'thumb', header: <span className="sr-only">{t('fields.preview')}</span>, render: (d) => <Thumb doc={d} />, className: 'doc-thumb-col' },
            { key: 'date', header: t('fields.date'), render: (d) => formatDate(d.documentDate ?? d.createdAt), className: 'num' },
            {
              key: 'title',
              header: t('fields.title'),
              render: (d) => (
                <Link to={`/documents/${d.id}`} onClick={(e) => e.stopPropagation()}>
                  {d.title || d.originalFilename}
                </Link>
              ),
            },
            ...(family
              ? [
                  {
                    key: 'person',
                    header: t('fields.person'),
                    render: (d: DocumentRead) => {
                      const owner = personById.get(d.personId)
                      return owner ? (
                        <span className="badge person" style={{ '--person': personColorVar(owner.color) } as CSSProperties}>
                          {owner.displayName}
                        </span>
                      ) : (
                        '–'
                      )
                    },
                  },
                ]
              : []),
            { key: 'kind', header: t('fields.kind'), render: (d) => t(`kinds.${d.kind}`) },
            { key: 'pages', header: t('fields.pages'), numeric: true, render: (d) => d.pageCount || '–' },
            { key: 'status', header: t('fields.status'), render: (d) => <StatusBadge doc={d} /> },
          ]}
        />
      )}
      {current && (
        <ContextPanel
          selectionKey={current.id}
          tabs={[
            {
              id: 'details',
              content: <DocumentDetails key={current.id} doc={current} canWrite={canWriteDoc(current)} showOpen onDeleted={() => setSelected(null)} />,
            },
            { id: 'text', label: t('tabs.text'), content: <DocumentTextPanel key={current.id} doc={current} /> },
            { id: 'notes', content: <DocumentNotesTab key={current.id} doc={current} canWrite={canWriteDoc(current)} /> },
          ]}
        />
      )}
      <UploadDialog
        open={dialog}
        onClose={() => setDialog(false)}
        defaultPersonId={personId}
        defaultKind={uploadKind}
        onUploaded={(ids) => {
          if (ids.length === 1) setSelected(ids[0])
        }}
      />
    </Page>
  )
}
