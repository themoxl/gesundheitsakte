/**
 * Lab matrix (docs/design.md §3 "Labor-Matrix"): codes as rows, collection dates as columns (newest first), grouped
 * by panel in collapsible groups, sticky header and first column, dense by default. Only verified values (backend);
 * values outside the printed reference get the warn tone with ↑/↓/! and screen-reader text, never red.
 * Toolbar: parameter filter, "Nur auffällige", groups, period, units, density, reference column; view preferences
 * per browser (matrixPrefs.ts). Right: Details · Quelle · Notizen of the clicked cell.
 */
import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Checkbox, EmptyState, Field, Icon, KeyValue, LoadingLine, PersonBadge, Select, StatusChip } from '@/core/ui'
import { labErrorMessage, labKeys, useLabCatalog, type MatrixCell, type MatrixRow, type UnitSystem } from './api'
import { OutMark, Seg, SourceView } from './components/bits'
import { DerivedDetails, ValueDetails, type LabSelection } from './components/Details'
import LabMatrixTable from './components/LabMatrixTable'
import { UnverifiedPanel } from './components/UnverifiedPanel'
import { useLabContextPanel } from './components/useLabContextPanel'
import { readMatrixPrefs, writeMatrixPrefs, type MatrixDensity } from './matrixPrefs'
import { hasOut, rowMatcher } from './matrixRows'
import ReportPage from './ReportPage'
import { yearsAgoIso } from './units'
import './labs.css'

type Range = '1' | '5' | 'all'

interface MatrixHistory {
  personId: string
  panel: string | null
  range: Range
  unitSystem: UnitSystem | null
  onlyAbnormal: boolean
  showRef: boolean
  density: MatrixDensity
  query: string
  filtersOpen: boolean
  collapsed: string[]
  matrixTop: number
  matrixLeft: number
  pageTop: number
}

function cellSelection(row: MatrixRow, cell: MatrixCell): LabSelection | null {
  if (row.kind === 'derived') {
    if (cell.valueNum === null) return null
    return {
      kind: 'derived',
      markerId: row.key.replace(/^derived:/, ''),
      name: row.name,
      date: cell.date,
      valueNum: cell.valueNum,
      unit: cell.unit ?? row.unit ?? '1',
      decimals: row.decimals,
    }
  }
  if (!cell.observationId) return null
  return {
    kind: 'value',
    observationId: cell.observationId,
    name: row.name,
    code: row.code,
    date: cell.date,
    valueNum: cell.valueNum,
    comparator: cell.comparator,
    valueText: cell.valueText,
    unit: cell.unit,
    refLow: cell.refLow,
    refHigh: cell.refHigh,
    refText: cell.refText,
    referenceStatus: cell.referenceStatus,
    refComparator: cell.refComparator,
    labFlag: cell.labFlag,
    out: cell.out,
    labName: cell.labName,
    documentId: cell.documentId,
    pageNo: cell.pageNo,
    converted: cell.converted,
    decimals: row.decimals,
    count: cell.count,
  }
}

export default function LabsPage() {
  const { t } = useTranslation('labs')
  const { person } = useActivePerson()
  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  return <LabWorkspace key={person.id} person={person} />
}

function LabWorkspace({ person }: { person: Person }) {
  const { t } = useTranslation('labs')
  const [params] = useSearchParams()
  const legacyNotes = params.get('tab') === 'recommendations'
  const report = params.get('tab') === 'report' || legacyNotes

  return (
    <Page
      title={t(report ? 'recommendations.tab' : 'nav.title')}
      fill
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <div className="lab-report-actions">
            <Link className="btn small" to="/labs/compare"><Icon name="activity" />{t('actions.compare')}</Link>
            {!report && <Link className="btn small" to="/labs?tab=report"><Icon name="document" />{t('recommendations.tab')}</Link>}
            {person.canWrite && (
              <>
                <Link className="btn small" to="/labs/new">{t('actions.entry')}</Link>
                <Link className="btn small" to="/labs/import">{t('actions.import')}</Link>
              </>
            )}
            <a className="btn small" href={`/api/v1/labs/export.csv?person_id=${encodeURIComponent(person.id)}`} download>{t('actions.export')}</a>
          </div>
        </>
      }
    >
      <div className="lab-workspace">
        <AreaNavButton>{t('nav.chooseView')}</AreaNavButton>
        <div className="lab-view">
          {report ? <ReportPage initialObservationId={params.get('observation') ?? undefined} initialManualOpen={legacyNotes} /> : <LabMatrixView person={person} />}
        </div>
      </div>
    </Page>
  )
}

function LabMatrixView({ person }: { person: Person }) {
  const { t } = useTranslation('labs')
  const navigate = useNavigate()
  const location = useLocation()
  const context = useLabContextPanel()
  const { matrixWidthReady } = context
  const [params] = useSearchParams()
  const personId = person.id
  const history: MatrixHistory | undefined = location.state?.labMatrix
  const previous = history?.personId === personId ? history : undefined
  const [stored] = useState(readMatrixPrefs)
  const [panel, setPanel] = useState<string | null>(previous?.panel ?? null)
  const [range, setRange] = useState<Range>(previous?.range ?? 'all')
  const [unitSystem, setUnitSystem] = useState<UnitSystem | null>(previous?.unitSystem ?? null)
  const [onlyAbnormal, setOnlyAbnormal] = useState(previous?.onlyAbnormal ?? stored.onlyAbnormal)
  const [showRef, setShowRef] = useState(previous?.showRef ?? stored.showRef)
  const [density, setDensity] = useState<MatrixDensity>(previous?.density ?? stored.density)
  const [query, setQuery] = useState(previous?.query ?? '')
  const [filtersOpen, setFiltersOpen] = useState(previous?.filtersOpen ?? false)
  const [collapsed, setCollapsed] = useState(() => new Set(previous?.collapsed ?? stored.collapsed))
  const filtersId = useId()
  const fillRef = useRef<HTMLDivElement>(null)
  const matrixRef = useRef<HTMLDivElement>(null)
  const restore = useRef(previous)
  const openingTrend = useRef(false)
  const [selected, setSelected] = useState<{ key: string; date: string } | null>(null)
  const [tab, setTab] = useState('details')
  const catalog = useLabCatalog()
  const dateFrom = range === 'all' ? null : yearsAgoIso(Number(range))
  const highlight = params.get('date')
  const highlightReport = params.get('report')

  useEffect(() => {
    writeMatrixPrefs({ collapsed: [...collapsed], onlyAbnormal, showRef, density })
  }, [collapsed, onlyAbnormal, showRef, density])

  const matrix = useQuery({
    queryKey: labKeys.matrix(personId, { dateFrom, unitSystem }),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/labs/matrix', {
          params: { query: { person_id: personId, date_from: dateFrom ?? undefined, unit_system: unitSystem ?? undefined } },
        }),
      ),
  })
  const data = matrix.data
  const system: UnitSystem = unitSystem ?? data?.unitSystem ?? 'conventional'
  const activePanel = data?.panels.some(({ id }) => id === panel) ? panel : null
  const panelLabel = useCallback((id: string) => t(`panels.${id}`, { defaultValue: id }), [t])
  const searching = query.trim() !== ''
  const searchedRows = useMemo(() => {
    const allRows = data?.rows ?? []
    const matches = rowMatcher(query, panelLabel)
    return matches ? allRows.filter(matches) : allRows
  }, [data, query, panelLabel])
  const matchingRows = useMemo(() => (onlyAbnormal ? searchedRows.filter(hasOut) : searchedRows), [searchedRows, onlyAbnormal])
  const panelCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const row of matchingRows) counts.set(row.panel, (counts.get(row.panel) ?? 0) + 1)
    return counts
  }, [matchingRows])
  const inPanel = useCallback((row: MatrixRow) => activePanel === null || row.panel === activePanel, [activePanel])
  const rows = useMemo(() => matchingRows.filter(inPanel), [matchingRows, inPanel])
  const abnormalCount = useMemo(() => searchedRows.filter((row) => inPanel(row) && hasOut(row)).length, [searchedRows, inPanel])
  const groupIds = useMemo(() => [...new Set(rows.map((row) => row.panel))], [rows])
  const allCollapsed = groupIds.length > 0 && groupIds.every((id) => collapsed.has(id))
  const dates = useMemo(() => {
    const used = new Set<string>()
    for (const row of rows) {
      for (const cell of row.cells) {
        if (!onlyAbnormal || cell.out) used.add(cell.date)
      }
    }
    return (data?.dates ?? []).filter((day) => used.has(day.date)).reverse()
  }, [data, onlyAbnormal, rows])
  const selectedRow = selected && rows.find((row) => row.key === selected.key)
  const selectedCell = selectedRow?.cells.find((cell) => cell.date === selected?.date && (!onlyAbnormal || cell.out))
  const sel = selectedRow && selectedCell ? cellSelection(selectedRow, selectedCell) : null
  useEffect(() => {
    const saved = restore.current
    const fill = fillRef.current
    const viewport = matrixRef.current
    if (!matrixWidthReady || !saved || !fill || !viewport) return
    // Let the table finish layout and its initial column selection before restoring.
    const frame = requestAnimationFrame(() => {
      fill.scrollTop = saved.pageTop
      viewport.scrollTop = saved.matrixTop
      viewport.scrollLeft = saved.matrixLeft
      restore.current = undefined
    })
    return () => cancelAnimationFrame(frame)
  }, [matrixWidthReady, rows.length])

  useTheaContext({
    module: 'labs',
    screen: 'matrix',
    personId,
    entities: [
      ...rows
        .filter((r) => r.kind === 'code' && r.code)
        .slice(0, 50)
        .map((r) => ({ type: 'observation_code', id: r.code as string, label: r.name })),
      ...rows.filter((r) => r.kind === 'derived').map((r) => ({ type: 'lab_marker', id: r.key.replace(/^derived:/, ''), label: r.name })),
    ],
    selection:
      sel?.kind === 'value'
        ? { type: 'observation', id: sel.observationId, label: formatDate(sel.date) }
        : null,
    viewText: t('matrix.viewText'),
  })

  const choose = (row: MatrixRow, cell: MatrixCell) => {
    setSelected({ key: row.key, date: cell.date })
    context.open()
  }
  async function openTrend(trend: string) {
    if (openingTrend.current) return
    openingTrend.current = true
    const labMatrix: MatrixHistory = {
      personId, panel, range, unitSystem, onlyAbnormal, showRef, density, query, filtersOpen, collapsed: [...collapsed],
      matrixTop: matrixRef.current?.scrollTop ?? 0,
      matrixLeft: matrixRef.current?.scrollLeft ?? 0,
      pageTop: fillRef.current?.scrollTop ?? 0,
    }
    try {
      // Save the view in the current history entry before adding the trend entry.
      await navigate({ pathname: location.pathname, search: location.search, hash: location.hash }, {
        replace: true, state: { ...location.state, labMatrix },
      })
      await navigate(trend, { state: { fromLabMatrix: true } })
    } finally {
      openingTrend.current = false
    }
  }
  function openRow(row: MatrixRow) {
    if (row.kind === 'derived') void openTrend(`/labs/derived/${row.key.replace(/^derived:/, '')}`)
    else if (row.code) void openTrend(`/labs/${row.code}`)
  }
  const marker = sel?.kind === 'derived' ? catalog.data?.markers.find((m) => m.id === sel.markerId) : undefined
  const empty = data !== undefined && (data.rows ?? []).length === 0

  return (
    <>
      <div className="lab-fill" ref={fillRef}>
        <div className="lab-matrix-toolbar">
          <div className="lab-toolbar-main">
            <div className="search lab-search">
              <Icon name="search" />
              <input type="search" value={query} onChange={(event) => setQuery(event.target.value)}
                placeholder={t('matrix.searchPlaceholder')} aria-label={t('matrix.search')} disabled={!data || empty} />
            </div>
            <StatusChip tone="warn" className="lab-abnormal-toggle" pressed={onlyAbnormal} count={abnormalCount}
              title={t('matrix.onlyAbnormalHint')} disabled={!data || empty} onClick={() => setOnlyAbnormal(!onlyAbnormal)}>
              {t('matrix.onlyAbnormal')}
            </StatusChip>
            <Button className="lab-filter-toggle" icon="filter" size="small" aria-controls={filtersId}
              aria-expanded={filtersOpen} onClick={() => setFiltersOpen(!filtersOpen)}>
              {t('matrix.filters')}
            </Button>
          </div>
          <div className="lab-matrix-filters" id={filtersId}>
            <Field label={t('matrix.groups')} className="lab-group-filter">
              <Select value={activePanel ?? ''} disabled={!data || empty} onChange={(event) => setPanel(event.target.value || null)}
                options={[
                  { value: '', label: `${t('matrix.allGroups')} (${matchingRows.length})` },
                  ...(data?.panels ?? []).map((p) => ({ value: p.id, label: `${panelLabel(p.id)} (${panelCounts.get(p.id) ?? 0})` })),
                ]}
              />
            </Field>
            <div className="lab-filter-control">
              <span className="small muted">{t('matrix.range')}</span>
              <Seg<Range>
                label={t('matrix.range')}
                value={range}
                onChange={setRange}
                options={[
                  { value: '1', label: t('matrix.oneYear') },
                  { value: '5', label: t('matrix.fiveYears') },
                  { value: 'all', label: t('range.all') },
                ]}
              />
            </div>
            <div className="lab-filter-control">
              <span className="small muted">{t('units.system')}</span>
              <Seg<UnitSystem>
                label={t('units.system')}
                value={system}
                onChange={setUnitSystem}
                options={[
                  { value: 'conventional', label: t('units.conventional') },
                  { value: 'si', label: t('units.si') },
                ]}
              />
            </div>
            <div className="lab-filter-control">
              <span className="small muted">{t('matrix.density')}</span>
              <Seg<MatrixDensity>
                label={t('matrix.density')}
                value={density}
                onChange={setDensity}
                options={[
                  { value: 'compact', label: t('matrix.compact') },
                  { value: 'comfort', label: t('matrix.comfort') },
                ]}
              />
            </div>
            <Checkbox label={t('matrix.refColumn')} checked={showRef} onChange={(event) => setShowRef(event.target.checked)} />
          </div>
        </div>
        <UnverifiedPanel personId={personId} canWrite={person.canWrite} />
        {matrix.isPending && <LoadingLine label={t('common:state.loading')} />}
        {matrix.error && <EmptyState error icon="alert" title={labErrorMessage(matrix.error, t)} />}
        {empty && range === 'all' && (
          <EmptyState
            icon="flask"
            title={t('matrix.empty')}
            text={t('matrix.emptyText')}
            action={
              person.canWrite ? (
                <Link className="btn primary" to="/labs/new">
                  {t('matrix.emptyAction')}
                </Link>
              ) : undefined
            }
          />
        )}
        {empty && range !== 'all' && (
          <EmptyState
            icon="flask"
            title={t('matrix.emptyRange')}
            action={<button type="button" className="btn small" onClick={() => setRange('all')}>{t('matrix.showAllDates')}</button>}
          />
        )}
        {data && !empty && rows.length === 0 && (searching ? (
          <EmptyState icon="search" compact title={t('matrix.noMatch', { query: query.trim() })}
            action={<button type="button" className="btn small" onClick={() => setQuery('')}>{t('matrix.clearSearch')}</button>} />
        ) : (
          <EmptyState icon="flask" title={t('matrix.noAbnormal')} />
        ))}
        {rows.length > 0 && (
          <div className="lab-matrix-meta">
            <p className="lab-legend">
              <span><OutMark flag="H" /> {t('matrix.legendAbove')}</span>
              <span><OutMark flag="L" /> {t('matrix.legendBelow')}</span>
              <span><OutMark flag="!" /> {t('matrix.legendDifferent')}</span>
              <span><span className="lab-legend-latest" aria-hidden="true" /> {t('matrix.legendLatest')}</span>
            </p>
            <span className="spacer" />
            <button type="button" className="text-btn" disabled={searching || collapsed.size === 0} onClick={() => setCollapsed(new Set())}>
              {t('matrix.expandAll')}
            </button>
            <button type="button" className="text-btn" disabled={searching || allCollapsed}
              onClick={() => setCollapsed((previousGroups) => new Set([...previousGroups, ...groupIds]))}>
              {t('matrix.collapseAll')}
            </button>
          </div>
        )}
        {rows.length > 0 && (
          <LabMatrixTable
            wrapRef={matrixRef}
            rows={rows}
            dates={dates}
            latestDate={data?.dates.at(-1)?.date}
            highlightDate={highlight}
            highlightReport={highlightReport}
            onlyAbnormal={onlyAbnormal}
            density={density}
            showRef={showRef}
            forceExpanded={searching}
            selected={sel ? selected : null}
            collapsed={collapsed}
            onToggleGroup={(group) => setCollapsed((previousGroups) => {
              const next = new Set(previousGroups)
              if (!next.delete(group)) next.add(group)
              return next
            })}
            onChoose={choose}
            onOpenRow={openRow}
          />
        )}
      </div>

      {(context.docked || sel) && <ContextPanel
        openOnPhone={sel !== null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          {
            id: 'details',
            content: !sel ? (
              <div className="stack">
                <p className="muted small">{t('matrix.pick')}</p>
                {data && (
                  <KeyValue
                    items={[
                      [t('matrix.values'), String(data.totalValues)],
                      [t('matrix.dates'), String(data.dates?.length ?? 0)],
                      [t('matrix.unverified'), String(data.unverifiedCount)],
                    ]}
                  />
                )}
              </div>
            ) : sel.kind === 'value' ? (
              <ValueDetails selection={sel} canWrite={person.canWrite} onOpenTrend={openTrend} />
            ) : (
              <DerivedDetails selection={sel} marker={marker} codes={catalog.data?.codes ?? []} onOpenTrend={openTrend} />
            ),
          },
          {
            id: 'source',
            content:
              sel?.kind === 'value' ? (
                <SourceView documentId={sel.documentId} pageNo={sel.pageNo} labName={sel.labName} />
              ) : sel?.kind === 'derived' ? (
                <p className="muted small">{t('source.derived')}</p>
              ) : (
                <p className="muted small">{t('matrix.pick')}</p>
              ),
          },
          {
            id: 'notes',
            content:
              sel?.kind === 'value' ? (
                <NotesPanel targetType="observation" targetId={sel.observationId} canWrite={person.canWrite} />
              ) : (
                <p className="muted small">{t('notes.pick')}</p>
              ),
          },
        ]}
      />}
    </>
  )
}
