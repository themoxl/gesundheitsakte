/**
 * Medikamente (docs/design.md "Liste + Detail"): table of the active person's medications as prescribed,
 * right sidebar Details · Quelle · Notizen. Record only - no dosing suggestions, no interaction checks.
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, Input, KeyValue, LoadingLine, PersonBadge, StatusChip, Table } from '@/core/ui'
import { listMedications, medicationKeys, type Medication, type MedicationDetail, type MedicationStatus } from './api'
import { MedicationDetails, useMedicationDetail } from './MedicationDetails'
import { MedicationForm } from './MedicationForm'
import { medicationError, ReachBadge, ScheduleDisplay, StatusBadge } from './parts'
import './medications.css'

type Filter = MedicationStatus | 'all'
const FILTERS: Filter[] = ['active', 'paused', 'stopped', 'all']

function SourceTab({ medication }: { medication: MedicationDetail | undefined }) {
  const { t } = useTranslation('medications')
  if (!medication) return <p className="muted small">{t('source.noDocument')}</p>
  return (
    <div className="stack">
      <KeyValue
        items={[
          [t('source.title'), t(`source.${medication.source}`, { defaultValue: medication.source })],
          [t('source.instance'), medication.bmpInstance ? <span className="mono tiny">{medication.bmpInstance}</span> : null],
          [t('source.section'), medication.bmpSection],
        ]}
      />
      {medication.documentId ? (
        <Link className="row" to={`/documents/${medication.documentId}`}>
          <Icon name="document" /> {t('source.document')}
        </Link>
      ) : (
        <p className="muted small">{t('source.noDocument')}</p>
      )}
    </div>
  )
}

export default function MedicationsPage() {
  const { t } = useTranslation('medications')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const [params, setParams] = useSearchParams()
  const selectedId = params.get('medication')
  const creating = params.get('new') === '1'
  const [editing, setEditing] = useState<MedicationDetail | null>(null)
  const [filter, setFilter] = useState<Filter>('active')
  const [query, setQuery] = useState('')

  const medications = useQuery({
    queryKey: medicationKeys.list(personId ?? '', 'all'),
    queryFn: () => listMedications(personId!, null),
    enabled: personId !== null,
  })
  const all = useMemo(() => medications.data?.items ?? [], [medications.data])
  const counts = useMemo(() => {
    const c: Record<Filter, number> = { active: 0, paused: 0, stopped: 0, all: all.length }
    for (const m of all) c[m.status] += 1
    return c
  }, [all])
  const rows = all.filter(
    (m) =>
      (filter === 'all' || m.status === filter) &&
      (!query || m.name.toLowerCase().includes(query.toLowerCase()) || (m.pzn ?? '').includes(query)),
  )
  const selected = all.find((m) => m.id === selectedId) ?? null
  const detail = useMedicationDetail(selected?.id ?? null)

  useTheaContext({
    module: 'medications',
    screen: selected ? 'detail' : 'list',
    personId,
    entities: rows.slice(0, 50).map((m) => ({ type: 'medication', id: m.id, label: m.name })),
    selection: selected ? { type: 'medication', id: selected.id, label: selected.name } : null,
    viewText: selected ? `${t('nav.title')} › ${selected.name}` : t('nav.title'),
  })

  const select = (id: string | null, mode: 'view' | 'new' = 'view') => {
    if (id || mode === 'new') openContext()
    const next = new URLSearchParams(params)
    next.delete('new')
    if (id) next.set('medication', id)
    else next.delete('medication')
    if (mode === 'new') next.set('new', '1')
    setParams(next, { replace: true })
    setEditing(null)
  }

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const canWrite = person.canWrite ?? false

  const detailsContent = creating ? (
    <MedicationForm
      key="new"
      personId={person.id}
      personName={person.displayName}
      personColor={person.color}
      medication={null}
      onDone={(id) => select(id)}
      onCancel={() => select(null)}
    />
  ) : editing ? (
    <MedicationForm
      key={editing.id}
      personId={person.id}
      personName={person.displayName}
      personColor={person.color}
      medication={editing}
      onDone={(id) => select(id)}
      onCancel={() => setEditing(null)}
    />
  ) : selected ? (
    <MedicationDetails medicationId={selected.id} canWrite={canWrite} onEdit={setEditing} onDeleted={() => select(null)} />
  ) : (
    <p className="muted small">{t('form.recordOnly')}</p>
  )

  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <Link className="btn" to="/medications/plan">
            <Icon name="document" /> {t('actions.plan')}
          </Link>
          {canWrite && (
            <Link className="btn" to="/medications/scan">
              <Icon name="scan" /> {t('actions.scan')}
            </Link>
          )}
          {canWrite && (
            <Button variant="primary" icon="plus" onClick={() => select(null, 'new')}>
              {t('actions.new')}
            </Button>
          )}
        </>
      }
    >
      <div className="toolbar med-toolbar">
        {FILTERS.map((f) => (
          <StatusChip key={f} tone={f === 'all' ? 'all' : f === 'active' ? 'ok' : 'neutral'} pressed={filter === f} count={counts[f]} onClick={() => setFilter(f)}>
            {t(`filters.${f}`)}
          </StatusChip>
        ))}
        <Input
          className="search"
          type="search"
          value={query}
          placeholder={t('filters.search')}
          aria-label={t('filters.search')}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      {medications.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : medications.isError ? (
        <EmptyState error icon="alert" title={t('loadError')} text={medicationError(medications.error, t)} action={<Button onClick={() => medications.refetch()}>{t('common:actions.retry')}</Button>} />
      ) : (
        <Table<Medication>
          caption={t('nav.title')}
          rows={rows}
          rowKey={(m) => m.id}
          selectedKey={selectedId}
          onRowClick={(m) => select(m.id)}
          empty={
            <EmptyState
              compact
              icon="pill"
              title={t('empty')}
              action={
                canWrite ? (
                  <Button variant="primary" onClick={() => select(null, 'new')}>
                    {t('emptyAction')}
                  </Button>
                ) : undefined
              }
            />
          }
          columns={[
            {
              key: 'name',
              header: t('fields.name'),
              render: (m) => (
                <span>
                  <strong>{m.name}</strong>
                  {m.strength ? <span className="muted"> {m.strength}</span> : null}
                </span>
              ),
            },
            {
              key: 'schedule',
              header: t('fields.schedule'),
              render: (m) =>
                m.schedule ? <ScheduleDisplay schedule={m.schedule} compact /> : m.asNeeded ? t('reach.as_needed') : '-',
            },
            { key: 'reason', header: t('fields.reason'), render: (m) => m.reason ?? '–' },
            { key: 'since', header: t('fields.since'), render: (m) => formatDate(m.schedule?.validFrom ?? m.startDate) },
            { key: 'reach', header: t('fields.reach'), render: (m) => <ReachBadge reach={m.reach} /> },
            { key: 'status', header: t('fields.status'), render: (m) => <StatusBadge status={m.status} /> },
          ]}
        />
      )}
      <ContextPanel
        initiallyOpen={false}
        selectionKey={creating ? 'new' : selected?.id ?? null}
        tabs={[
          { id: 'details', content: detailsContent },
          { id: 'source', content: <SourceTab medication={detail.data} /> },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel key={selected.id} targetType="medication" targetId={selected.id} canWrite={canWrite} />
            ) : (
              <p className="muted small">{t('empty')}</p>
            ),
          },
        ]}
      />
    </Page>
  )
}
