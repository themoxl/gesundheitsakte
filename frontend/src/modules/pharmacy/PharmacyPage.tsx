/**
 * Hausapotheke (docs/design.md "Liste + Detail"): packages of the active person plus household packages,
 * filters by expiry state, scope and location, Reichweite of the person's medications. Right sidebar:
 * Details · Quelle · Notizen. Deep link `?item=<id>`, `?new=1`, `?state=<expired|soon|ok|unknown>`.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { formatDate } from '@/core/format'
import { Button, Checkbox, EmptyState, Icon, LoadingLine, StatusChip, Table, cx } from '@/core/ui'
import {
  EXPIRY_STATES,
  getItem,
  getOverview,
  listItems,
  pharmacyKeys,
  type ExpiryState,
  type PharmacyItem,
} from './api'
import { ItemDetails, ItemSource } from './ItemDetails'
import { ItemForm } from './ItemForm'
import { ReachPanel } from './ReachPanel'
import { amountText, expiryText, openedUntilText, OwnerBadge, pharmacyError, StateBadge, StatusBadge, STATE_TONES, useWriteAccess } from './shared'
import './pharmacy.css'

type StateFilter = ExpiryState | 'all'
const NO_LOCATION = '\u0000none'

function isStateFilter(value: string | null): value is ExpiryState {
  return value !== null && (EXPIRY_STATES as string[]).includes(value)
}

export default function PharmacyPage() {
  const { t } = useTranslation('pharmacy')
  const navigate = useNavigate()
  const { person, persons } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const access = useWriteAccess()
  const [params, setParams] = useSearchParams()
  const selectedId = params.get('item')
  const creating = params.get('new') === '1'
  const stateParam = params.get('state')

  const [scopeChoice, setScopeChoice] = useState<'person' | 'household'>('person')
  const scope = personId ? scopeChoice : 'household'
  const [stateFilter, setStateFilter] = useState<StateFilter>(isStateFilter(stateParam) ? stateParam : 'all')
  const [showInactive, setShowInactive] = useState(false)
  const [search, setSearch] = useState('')
  const [location, setLocation] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [tab, setTab] = useState('details')

  useEffect(() => {
    if (isStateFilter(stateParam)) setStateFilter(stateParam)
  }, [stateParam])

  const items = useQuery({
    queryKey: pharmacyKeys.items(personId, scope, showInactive),
    queryFn: () => listItems({ personId, scope, statuses: showInactive ? undefined : ['in_stock'] }),
    // keep the table while another scope loads - but never show the previous person's packages
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[2] === (personId ?? '') ? previous : undefined),
  })
  const overview = useQuery({
    queryKey: pharmacyKeys.overview(personId),
    queryFn: () => getOverview(personId),
    enabled: personId !== null,
  })

  const allItems = useMemo(() => items.data?.items ?? [], [items.data])
  const searched = useMemo(() => {
    const needle = search.trim().toLocaleLowerCase()
    if (!needle) return allItems
    return allItems.filter((i) =>
      [i.name, i.strength, i.form, i.pzn, i.location, i.batch].some((v) => v?.toLocaleLowerCase().includes(needle)),
    )
  }, [allItems, search])
  const locations = useMemo(() => {
    const counts = new Map<string, number>()
    for (const item of searched) counts.set(item.location ?? NO_LOCATION, (counts.get(item.location ?? NO_LOCATION) ?? 0) + 1)
    return [...counts.entries()].sort(([a], [b]) => (a === NO_LOCATION ? 1 : b === NO_LOCATION ? -1 : a.localeCompare(b)))
  }, [searched])
  // a chosen location that no longer exists in the list (other scope, search) does not filter
  const activeLocation = location !== null && locations.some(([key]) => key === location) ? location : null
  const base = useMemo(
    () => (activeLocation === null ? searched : searched.filter((i) => (i.location ?? NO_LOCATION) === activeLocation)),
    [searched, activeLocation],
  )
  const counts = useMemo(() => {
    const result: Record<ExpiryState, number> = { expired: 0, soon: 0, ok: 0, unknown: 0 }
    for (const item of base) result[item.expiryState] += 1
    return result
  }, [base])
  const visible = stateFilter === 'all' ? base : base.filter((i) => i.expiryState === stateFilter)

  // a selected package that is filtered out (or used up) is loaded on its own
  const listed = selectedId ? allItems.find((i) => i.id === selectedId) : undefined
  const single = useQuery({
    queryKey: pharmacyKeys.item(selectedId ?? ''),
    queryFn: () => getItem(selectedId!),
    enabled: !!selectedId && !listed && items.isSuccess,
  })
  const selected: PharmacyItem | null = listed ?? (selectedId ? (single.data ?? null) : null)

  // a person switch drops the selection (not on the first render: deep links must survive)
  const previousPerson = useRef(personId)
  useEffect(() => {
    if (previousPerson.current !== null && previousPerson.current !== personId) {
      setEditing(false)
      setParams(
        (current) => {
          current.delete('item')
          return current
        },
        { replace: true },
      )
    }
    previousPerson.current = personId
  }, [personId, setParams])

  useTheaContext({
    module: 'pharmacy',
    screen: creating ? 'quick-entry' : selected ? 'detail' : 'list',
    personId,
    entities: visible.slice(0, 50).map((i) => ({ type: 'pharmacy_item', id: i.id, label: i.name })),
    selection: selected ? { type: 'pharmacy_item', id: selected.id, label: selected.name } : null,
    viewText: selected ? `${t('nav.title')} › ${selected.name}` : t('nav.title'),
  })

  const select = (id: string | null, extra: { new?: boolean } = {}) => {
    if (id || extra.new) openContext()
    setEditing(false)
    setTab('details')
    setParams(
      (current) => {
        current.delete('item')
        current.delete('new')
        if (id) current.set('item', id)
        if (extra.new) current.set('new', '1')
        return current
      },
      { replace: true },
    )
  }

  const filtersActive = search.trim() !== '' || activeLocation !== null || stateFilter !== 'all'
  const canWriteSelected = selected ? access.canWrite(selected.personId) : false
  const defaultOwner = scope === 'person' && person?.canWrite ? personId : access.household ? null : (access.writablePersons[0]?.id ?? null)

  let details
  if (creating && access.any) {
    details = (
      <ItemForm
        key={`new-${defaultOwner ?? ''}`}
        defaultOwner={defaultOwner}
        onDone={(saved) => select(saved.id)}
        onCancel={() => select(null)}
      />
    )
  } else if (selected && editing) {
    details = <ItemForm key={`edit-${selected.id}`} item={selected} onDone={() => setEditing(false)} onCancel={() => setEditing(false)} />
  } else if (selected) {
    details = (
      <ItemDetails
        item={selected}
        persons={persons}
        canWrite={canWriteSelected}
        onEdit={() => setEditing(true)}
        onDeleted={() => select(null)}
      />
    )
  } else if (selectedId && single.isPending && single.fetchStatus !== 'idle') {
    details = <LoadingLine label={t('common:state.loading')} />
  } else {
    details = (
      <EmptyState
        compact
        icon="box"
        title={selectedId && single.error ? pharmacyError(single.error, t) : t('details.selectHint')}
        error={!!(selectedId && single.error)}
      />
    )
  }

  const chipLabel = (state: StateFilter) =>
    state === 'soon' ? t('filters.soon', { months: overview.data?.soonMonths ?? 3 }) : t(`filters.${state}`)

  return (
    <Page
      title={t('nav.title')}
      actions={
        access.any ? (
          <>
            <Button variant="ghost" icon="plus" onClick={() => select(null, { new: true })}>
              {t('page.addManual')}
            </Button>
            <Button variant="primary" icon="scan" onClick={() => navigate('/pharmacy/scan')}>
              {t('page.scan')}
            </Button>
          </>
        ) : undefined
      }
    >
      {locations.length > 0 && (
        <SidebarSlot>
          <div className="nav-section">{t('locations.title')}</div>
          <div className="nav pha-locations" role="group" aria-label={t('locations.title')}>
            <button
              type="button"
              className={cx('nav-item', activeLocation === null && 'active')}
              aria-pressed={activeLocation === null}
              onClick={() => setLocation(null)}
            >
              <Icon name="box" />
              <span className="nav-label">{t('locations.all')}</span>
              <span className="nav-count">{searched.length}</span>
            </button>
            {locations.map(([key, count]) => (
              <button
                key={key}
                type="button"
                className={cx('nav-item', activeLocation === key && 'active')}
                aria-pressed={activeLocation === key}
                onClick={() => setLocation(activeLocation === key ? null : key)}
              >
                <span className="nav-label">{key === NO_LOCATION ? t('locations.none') : key}</span>
                <span className="nav-count">{count}</span>
              </button>
            ))}
          </div>
        </SidebarSlot>
      )}

      <div className="pha-page stack">
        <div className="toolbar pha-toolbar">
          <div className="row wrap pha-chips" role="group" aria-label={t('filters.label')}>
            {(['all', ...EXPIRY_STATES] as StateFilter[]).map((state) => (
              <StatusChip
                key={state}
                tone={state === 'all' ? 'all' : STATE_TONES[state]}
                pressed={stateFilter === state}
                count={state === 'all' ? base.length : counts[state]}
                onClick={() => setStateFilter(state)}
              >
                {chipLabel(state)}
              </StatusChip>
            ))}
          </div>
          <div className="row wrap pha-toolbar-right">
            {personId && (
              <div className="seg" role="group" aria-label={t('scope.label')}>
                <button type="button" aria-pressed={scope === 'person'} onClick={() => setScopeChoice('person')}>
                  {t('scope.person', { name: person?.displayName ?? '' })}
                </button>
                <button type="button" aria-pressed={scope === 'household'} onClick={() => setScopeChoice('household')}>
                  {t('scope.household')}
                </button>
              </div>
            )}
            <label className="search pha-search">
              <Icon name="search" />
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t('page.search')}
                aria-label={t('page.searchLabel')}
              />
            </label>
          </div>
        </div>
        <div className="row wrap pha-subbar">
          <span className="muted small">{t('page.count', { count: visible.length })}</span>
          <span className="spacer" />
          <Checkbox label={t('page.showInactive')} checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
        </div>

        {items.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : items.error ? (
          <EmptyState compact error icon="alert" title={pharmacyError(items.error, t)} />
        ) : (
          <Table<PharmacyItem>
            caption={t('page.tableCaption')}
            rows={visible}
            rowKey={(i) => i.id}
            selectedKey={selectedId}
            onRowClick={(i) => select(i.id)}
            empty={
              allItems.length === 0 && !filtersActive ? (
                <EmptyState
                  icon="box"
                  title={t('empty.title')}
                  text={t('empty.text')}
                  action={
                    access.any ? (
                      <Button variant="primary" icon="scan" onClick={() => navigate('/pharmacy/scan')}>
                        {t('empty.action')}
                      </Button>
                    ) : undefined
                  }
                />
              ) : (
                <EmptyState compact icon="filter" title={t('empty.filtered')} />
              )
            }
            columns={[
              {
                key: 'name',
                header: t('columns.name'),
                render: (i) => (
                  <span className="pha-name">
                    <strong>{i.name}</strong>
                    {(i.strength || i.form) && <span className="muted small">{[i.strength, i.form].filter(Boolean).join(' · ')}</span>}
                    <StatusBadge status={i.status} />
                  </span>
                ),
              },
              { key: 'owner', header: t('columns.owner'), render: (i) => <OwnerBadge personId={i.personId} persons={persons} /> },
              {
                key: 'expiry',
                header: t('columns.expiry'),
                className: 'pha-nowrap',
                render: (i) => {
                  const opened = openedUntilText(i, t)
                  return (
                    <span className="pha-expiry">
                      <span className="num">{expiryText(i)}</span>
                      {opened && <span className="muted small">{opened}</span>}
                    </span>
                  )
                },
              },
              { key: 'state', header: t('columns.state'), render: (i) => <StateBadge state={i.expiryState} /> },
              { key: 'amount', header: t('columns.amount'), numeric: true, className: 'pha-nowrap', render: (i) => amountText(i) },
              { key: 'location', header: t('columns.location'), render: (i) => i.location ?? '–' },
              {
                key: 'opened',
                header: t('columns.opened'),
                className: 'pha-nowrap',
                render: (i) => (i.openedAt ? formatDate(i.openedAt) : '–'),
              },
            ]}
          />
        )}

        {person && (
          <ReachPanel
            personName={person.displayName}
            reach={overview.data?.reach}
            loading={overview.isPending}
            leadDays={overview.data?.leadDays}
          />
        )}
        <p className="muted tiny">{t('recordOnly')}</p>
      </div>

      <ContextPanel
        initiallyOpen={false}
        selectionKey={creating ? 'new' : selectedId}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', content: details },
          {
            id: 'source',
            content: selected ? <ItemSource item={selected} /> : <p className="muted small">{t('details.selectHint')}</p>,
          },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel key={selected.id} targetType="pharmacy_item" targetId={selected.id} canWrite={canWriteSelected} />
            ) : (
              <p className="muted small">{t('details.selectHint')}</p>
            ),
          },
        ]}
      />
    </Page>
  )
}
