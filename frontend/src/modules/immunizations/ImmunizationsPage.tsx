/**
 * Impfungen: chronological vaccination record and catalog status by disease.
 * The right sidebar shows details, sources and notes.
 * `/immunizations/:immunizationId` selects an entry, `?new=1` opens the create form.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, LoadingLine, PersonBadge } from '@/core/ui'
import { getCatalog, getOverview, immunizationKeys, listImmunizations, localName, type Immunization, type TargetStatus } from './api'
import { DiseaseView } from './DiseaseView'
import { ImmunizationForm } from './ImmunizationForm'
import { DiseaseDetails, EntryDetails, EntrySources } from './ImmunizationPanels'
import { VaccinationRecord } from './VaccinationRecord'
import './immunizations.css'

type Mode = 'view' | 'create' | 'edit'
type View = 'diseases' | 'entries'

function matches(entry: Immunization, needle: string): boolean {
  if (!needle) return true
  const hay = [entry.vaccineName, entry.batch ?? '', entry.productName ?? '', ...entry.targetNames].join(' ').toLocaleLowerCase()
  return needle
    .toLocaleLowerCase()
    .split(/\s+/)
    .every((word) => hay.includes(word))
}

export default function ImmunizationsPage() {
  const { t, i18n } = useTranslation('immunizations')
  const navigate = useNavigate()
  const { immunizationId } = useParams()
  const [params, setParams] = useSearchParams()
  const { person, personId } = useActivePerson()
  const { drawer, setDrawer, setRight } = useLayout()
  const [selectedId, setSelectedId] = useState<string | null>(immunizationId ?? null)
  const [targetId, setTargetId] = useState<string | null>(null)
  const [mode, setMode] = useState<Mode>(params.get('new') === '1' ? 'create' : 'view')
  const [view, setView] = useState<View>('entries')
  const [showCatalog, setShowCatalog] = useState(false)
  const [context, setContext] = useState<{ entryId: string | null; tab: string }>({ entryId: null, tab: 'details' })
  const [q, setQ] = useState('')
  const canWrite = person?.canWrite ?? false

  useEffect(() => {
    setSelectedId(immunizationId ?? null)
    if (immunizationId) {
      setTargetId(null)
      setMode('view')
    }
  }, [immunizationId])
  useEffect(() => {
    if (params.get('new') === '1') setMode('create')
  }, [params])

  const entries = useQuery({
    queryKey: immunizationKeys.list(personId ?? ''),
    queryFn: ({ signal }) => listImmunizations(personId!, signal),
    enabled: personId !== null,
  })
  const overview = useQuery({
    queryKey: immunizationKeys.overview(personId ?? ''),
    queryFn: () => getOverview(personId!),
    enabled: personId !== null && view === 'diseases',
  })
  const catalog = useQuery({
    queryKey: immunizationKeys.catalog,
    queryFn: getCatalog,
    enabled: view === 'diseases' && showCatalog && overview.data?.catalogLoaded === true,
  })
  const all = useMemo(() => entries.data?.items ?? [], [entries.data])
  const rows = all.filter((e) => matches(e, q.trim()))
  const selected = all.find((e) => e.id === selectedId) ?? null
  const contextTab = context.entryId === selected?.id ? context.tab : 'details'
  const diseaseTargets = useMemo(() => {
    if (!showCatalog || !overview.data?.catalogLoaded) return overview.data?.targets ?? []
    const targets = new Map<string, TargetStatus>(overview.data?.targets.map((target) => [target.targetId, target]))
    for (const { id, names } of catalog.data?.targets ?? []) {
      if (!targets.has(id)) targets.set(id, { targetId: id, names, doses: [], lastDoseOn: null, rules: [] })
    }
    return [...targets.values()].sort((a, b) => localName(a.names, i18n.language).localeCompare(localName(b.names, i18n.language), i18n.language))
  }, [overview.data, catalog.data, showCatalog, i18n.language])
  const target = view === 'diseases' ? diseaseTargets.find((entry) => entry.targetId === targetId) ?? null : null
  const hasDetails = mode === 'create' || selected !== null || target !== null

  useEffect(() => {
    if (!hasDetails || !window.matchMedia('(max-width: 720px)').matches) return
    // The shell closes drawers on path changes. Open the selected details after that effect.
    const frame = requestAnimationFrame(() => setDrawer('right'))
    return () => cancelAnimationFrame(frame)
  }, [hasDetails, immunizationId, setDrawer])

  useEffect(() => {
    if (!hasDetails && drawer === 'right') setDrawer('')
  }, [drawer, hasDetails, setDrawer])

  useTheaContext({
    module: 'immunizations',
    screen: selected ? 'detail' : view === 'diseases' ? 'overview' : 'list',
    personId,
    entities: all.slice(0, 100).map((e) => ({ type: 'immunization', id: e.id, label: e.vaccineName })),
    selection: selected ? { type: 'immunization', id: selected.id, label: selected.vaccineName } : null,
    viewText: selected
      ? `${t('nav.title')} › ${selected.vaccineName}`
      : target
        ? `${t('nav.title')} › ${localName(target.names, i18n.language)}`
        : `${t('nav.title')} › ${t(view === 'diseases' ? 'view.diseases' : 'view.entries')}`,
  })

  const showDetails = (entryId: string | null = null) => {
    setContext({ entryId, tab: 'details' })
    if (window.matchMedia('(max-width: 720px)').matches) setDrawer('right')
    else setRight('open')
  }
  const selectEntry = (id: string | null) => {
    setSelectedId(id)
    setTargetId(null)
    setMode('view')
    if (id) showDetails(id)
    navigate(id ? `/immunizations/${id}` : '/immunizations', { replace: true })
  }
  const selectTarget = (id: string) => {
    setTargetId(id)
    setMode('view')
    showDetails()
    if (selectedId) {
      setSelectedId(null)
      navigate('/immunizations', { replace: true })
    }
  }
  const startCreate = () => {
    setMode('create')
    setSelectedId(null)
    setTargetId(null)
    showDetails()
    if (immunizationId) navigate('/immunizations', { replace: true })
  }
  const closeForm = () => {
    setMode('view')
    if (params.get('new')) {
      params.delete('new')
      setParams(params, { replace: true })
    }
  }

  if (!person || !personId) {
    return (
      <Page title={t('nav.title')}>
        <EmptyState icon="users" title={t('noPerson')} action={<Link className="btn primary" to="/persons">{t('managePersons')}</Link>} />
      </Page>
    )
  }

  const form = (
    <ImmunizationForm
      key={mode === 'edit' ? selected?.id : 'new'}
      personId={personId}
      personName={person.displayName}
      personColor={person.color}
      initial={mode === 'edit' ? selected : null}
      onSaved={(saved) => {
        closeForm()
        selectEntry(saved.id)
      }}
      onCancel={closeForm}
    />
  )

  const detailsContent =
    mode === 'create' || (mode === 'edit' && selected) ? (
      form
    ) : selected ? (
      <EntryDetails key={selected.id} entry={selected} canWrite={canWrite} onEdit={() => setMode('edit')} onDeleted={() => selectEntry(null)} />
    ) : target ? (
      <DiseaseDetails key={target.targetId} target={target} onSelectEntry={selectEntry} />
    ) : null

  const activeQuery = view === 'entries' ? entries : overview
  const { isPending: loading, error } = activeQuery

  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {canWrite && (
            <Button variant="primary" icon="plus" onClick={startCreate}>
              {t('actions.new')}
            </Button>
          )}
        </>
      }
    >
      <div className="toolbar imm-toolbar">
        <div className="seg" role="group" aria-label={t('view.label')}>
          <button type="button" aria-pressed={view === 'entries'} onClick={() => {
            setView('entries')
            setTargetId(null)
          }}>
            {t('view.entries')}
          </button>
          <button type="button" aria-pressed={view === 'diseases'} onClick={() => setView('diseases')}>
            {t('view.diseases')}
          </button>
        </div>
        {view === 'entries' && (
          <label className="search">
            <Icon name="search" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
          </label>
        )}
        {view === 'diseases' && overview.data?.catalogLoaded && (
          <Button size="small" aria-pressed={showCatalog} onClick={() => {
            if (showCatalog && !overview.data.targets.some((entry) => entry.targetId === targetId)) setTargetId(null)
            setShowCatalog(!showCatalog)
          }}>
            {t('disease.showCatalog')}
          </Button>
        )}
      </div>
      {loading && <LoadingLine label={t('common:state.loading')} />}
      {error && <EmptyState error icon="alert" title={errorMessage(error, t)} />}
      {view === 'entries' && entries.data && (
        <VaccinationRecord
          rows={rows}
          total={all.length}
          selectedEntryId={selectedId}
          onSelectEntry={selectEntry}
          firstEntryAction={canWrite ? (
            <Button variant="primary" icon="plus" onClick={startCreate}>
              {t('actions.first')}
            </Button>
          ) : undefined}
        />
      )}
      {view === 'diseases' && overview.data && (
        <>
          {showCatalog && catalog.isFetching && <LoadingLine label={t('common:state.loading')} />}
          {showCatalog && catalog.error && <EmptyState compact error icon="alert" title={errorMessage(catalog.error, t)} />}
          <DiseaseView
            overview={overview.data}
            targets={diseaseTargets}
            selectedTargetId={targetId}
            selectedEntryId={selectedId}
            onSelectTarget={selectTarget}
            onSelectEntry={selectEntry}
          />
        </>
      )}
      {hasDetails && (
        <ContextPanel
          active={contextTab}
          onActiveChange={(tab) => setContext({ entryId: selected?.id ?? null, tab })}
          tabs={
            selected && mode === 'view'
              ? [
                  { id: 'details', content: detailsContent },
                  { id: 'source', content: <EntrySources key={selected.id} entry={selected} canWrite={canWrite} /> },
                  {
                    id: 'notes',
                    content: <NotesPanel key={selected.id} targetType="immunization" targetId={selected.id} canWrite={canWrite} />,
                  },
                ]
              : [{ id: 'details', content: detailsContent }]
          }
        />
      )}
    </Page>
  )
}
