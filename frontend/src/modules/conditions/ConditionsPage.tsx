/**
 * Diagnosen (docs/design.md §3 "Liste + Detail"): status chips + search, table in the middle, right sidebar
 * Details · Quelle · Notizen. `/conditions/:conditionId` selects a row, `?new=1` opens the create form.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { BodyFilter, useBodyFilter } from '@/core/body/BodyFilter'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, LoadingLine, PersonBadge, StatusChip, Table } from '@/core/ui'
import { conditionKeys, formatPartial, listConditions, STATUSES, type Condition, type ConditionStatus } from './api'
import { ConditionForm } from './ConditionForm'
import { ConditionDetails, ConditionSources, StatusBadge } from './ConditionPanels'
import './conditions.css'

type Mode = 'view' | 'create' | 'edit'

function matches(condition: Condition, needle: string): boolean {
  if (!needle) return true
  const hay = [condition.displayText, condition.icd10Code ?? '', condition.icd10Title ?? ''].join(' ').toLocaleLowerCase()
  return needle
    .toLocaleLowerCase()
    .split(/\s+/)
    .every((word) => hay.includes(word))
}

export default function ConditionsPage() {
  const { t } = useTranslation('conditions')
  const navigate = useNavigate()
  const { conditionId } = useParams()
  const [params, setParams] = useSearchParams()
  const { person, personId } = useActivePerson()
  const { openContext } = useLayout()
  const [selectedId, setSelectedId] = useState<string | null>(conditionId ?? null)
  const [mode, setMode] = useState<Mode>(params.get('new') === '1' ? 'create' : 'view')
  const [filter, setFilter] = useState<ConditionStatus | 'all'>('all')
  const [q, setQ] = useState('')
  const canWrite = person?.canWrite ?? false
  const body = useBodyFilter('condition', personId)

  useEffect(() => {
    if (conditionId) {
      setSelectedId(conditionId)
      setMode('view')
    }
  }, [conditionId])
  useEffect(() => {
    if (params.get('new') === '1') setMode('create')
  }, [params])

  const query = useQuery({
    queryKey: conditionKeys.list(personId ?? ''),
    queryFn: () => listConditions(personId!),
    enabled: personId !== null,
  })
  const all = useMemo(() => query.data?.items ?? [], [query.data])
  const counts = useMemo(() => {
    const map = new Map<ConditionStatus, number>()
    for (const c of all) map.set(c.status, (map.get(c.status) ?? 0) + 1)
    return map
  }, [all])
  const rows = all.filter((c) => (filter === 'all' || c.status === filter) && matches(c, q.trim()) && body.matches(c.id))
  const selected = all.find((c) => c.id === selectedId) ?? null

  useTheaContext({
    module: 'conditions',
    screen: selected ? 'detail' : 'list',
    personId,
    entities: rows.slice(0, 100).map((c) => ({ type: 'condition', id: c.id, label: c.displayText })),
    selection: selected ? { type: 'condition', id: selected.id, label: selected.displayText } : null,
    viewText: selected ? `${t('nav.title')} › ${selected.displayText}` : t('nav.title'),
  })

  const select = (id: string | null) => {
    if (id) openContext()
    setSelectedId(id)
    setMode('view')
    navigate(`${id ? `/conditions/${id}` : '/conditions'}${body.search}`, { replace: true })
  }
  const startCreate = () => {
    openContext()
    setMode('create')
    setSelectedId(null)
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
    <ConditionForm
      key={mode === 'edit' ? selected?.id : 'new'}
      personId={personId}
      personName={person.displayName}
      personColor={person.color}
      initial={mode === 'edit' ? selected : null}
      onSaved={(saved) => {
        closeForm()
        select(saved.id)
      }}
      onCancel={closeForm}
    />
  )

  const detailsContent =
    mode === 'create' || (mode === 'edit' && selected) ? (
      form
    ) : selected ? (
      <ConditionDetails
        key={selected.id}
        condition={selected}
        canWrite={canWrite}
        onEdit={() => setMode('edit')}
        onDeleted={() => select(null)}
      />
    ) : (
      <EmptyState compact icon="stethoscope" title={t('details.empty')} />
    )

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
      <div className="toolbar">
        <div className="row wrap" role="group" aria-label={t('filter.label')}>
          <StatusChip tone="all" pressed={filter === 'all'} count={all.length} onClick={() => setFilter('all')}>
            {t('filter.all')}
          </StatusChip>
          {STATUSES.map((status) => (
            <StatusChip key={status} pressed={filter === status} count={counts.get(status) ?? 0} onClick={() => setFilter(status)}>
              {t(`status.${status}`)}
            </StatusChip>
          ))}
        </div>
        <BodyFilter filter={body} />
        <label className="search">
          <Icon name="search" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
        </label>
      </div>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState error icon="alert" title={errorMessage(query.error, t)} />}
      {query.data &&
        (all.length === 0 ? (
          <EmptyState
            icon="stethoscope"
            title={t('empty.title')}
            text={t('empty.text')}
            action={
              canWrite ? (
                <Button variant="primary" icon="plus" onClick={startCreate}>
                  {t('actions.first')}
                </Button>
              ) : undefined
            }
          />
        ) : (
          <Table<Condition>
            caption={t('nav.title')}
            rows={rows}
            rowKey={(c) => c.id}
            selectedKey={selectedId}
            onRowClick={(c) => select(c.id)}
            empty={body.empty ?? <EmptyState compact icon="filter" title={t('empty.noResults')} />}
            columns={[
              {
                key: 'displayText',
                header: t('fields.displayText'),
                render: (c) => (
                  <div className="cond-name">
                    <span>{c.displayText}</span>
                    {c.icd10Title && c.icd10Title !== c.displayText && <span className="tiny muted">{c.icd10Title}</span>}
                  </div>
                ),
              },
              { key: 'icd10Code', header: t('columns.code'), className: 'mono', render: (c) => c.icd10Code ?? '–' },
              { key: 'status', header: t('fields.status'), render: (c) => <StatusBadge status={c.status} /> },
              { key: 'onset', header: t('fields.onset'), className: 'num', render: (c) => formatPartial(c.onset) || '–' },
              {
                key: 'sources',
                header: t('fields.source'),
                render: (c) =>
                  c.sources.length ? (
                    <span className="cond-src-icon" title={t('source.count', { count: c.sources.length })}>
                      <Icon name="document" />
                      <span className="sr-only">{t('source.count', { count: c.sources.length })}</span>
                    </span>
                  ) : (
                    <span className="muted">–</span>
                  ),
              },
            ]}
          />
        ))}
      <ContextPanel
        initiallyOpen={false}
        selectionKey={mode !== 'view' ? `${mode}:${selected?.id ?? 'new'}` : selected?.id ?? null}
        tabs={
          selected && mode === 'view'
            ? [
                { id: 'details', content: detailsContent },
                { id: 'source', content: <ConditionSources key={selected.id} condition={selected} canWrite={canWrite} /> },
                {
                  id: 'notes',
                  content: <NotesPanel key={selected.id} targetType="condition" targetId={selected.id} canWrite={canWrite} />,
                },
              ]
            : [{ id: 'details', content: detailsContent }]
        }
      />
    </Page>
  )
}
