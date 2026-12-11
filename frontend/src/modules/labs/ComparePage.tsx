/** Interactive longitudinal comparison of confirmed laboratory measurements. */
import { useQueries, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { useLayout } from '@/core/layout/LayoutProvider'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, DateInput, EmptyState, Field, Input, LoadingLine, PersonBadge, Select, Table } from '@/core/ui'
import { labErrorMessage, labKeys, type CompareRow, type MatrixCell, type UnitSystem } from './api'
import { FlagChip, Seg, SourceView } from './components/bits'
import { ValueDetails, type ValueSelection } from './components/Details'
import { AlignedCompareChart, IndexCompareChart } from './components/CompareCharts'
import { comparablePoints, matrixPoints, periodChange, selectPoint, sortedPoints, withinPeriod, type ComparisonPoint, type ComparisonSeries } from './components/compareModel'
import { formatDelta, formatRange, formatValue, formatValueWithUnit, referenceMessage, referenceStatus, searchKey, unitLabel, yearsAgoIso } from './units'
import './labs.css'
import './compare.css'

type Mode = 'trend' | 'pair'
type Period = 'all' | '1' | '5' | 'custom'
const MAX_SELECTED = 6

function CellValue({ cell, row, onPick }: { cell: MatrixCell | null; row: CompareRow; onPick: (value: ValueSelection) => void }) {
  if (!cell) return <span className="muted">–</span>
  const content = <>{formatValue(cell, row.decimals)}{cell.unit && row.unit && cell.unit !== row.unit && <small className="lab-cell-unit"> {unitLabel(cell.unit)}</small>} <FlagChip flag={cell.out} /></>
  const selection = matrixPoints([cell])[0]
  return selection ? <button className="lab-compare-value" type="button" onClick={() => onPick(selectPoint(row, selection))}>{content}</button>
    : <span className={cell.out ? 'lab-out' : undefined}>{content}</span>
}

function PairComparison({ person, unitSystem, onPick }: { person: Person; unitSystem: UnitSystem | null; onPick: (value: ValueSelection) => void }) {
  const { t } = useTranslation('labs')
  const [dateA, setDateA] = useState<string | null>(null)
  const [dateB, setDateB] = useState<string | null>(null)
  const compare = useQuery({
    queryKey: [...labKeys.compare(person.id, dateA, dateB), unitSystem],
    queryFn: () => unwrap(api.GET('/api/v1/labs/compare', {
      params: { query: { person_id: person.id, date_a: dateA ?? undefined, date_b: dateB ?? undefined, unit_system: unitSystem ?? undefined } },
    })),
  })
  const data = compare.data
  const options = (data?.dates ?? []).map((date) => ({ value: date, label: formatDate(date) }))
  return <section className="lab-compare-card stack">
    <div className="toolbar lab-compare-pick">
      <Field label={t('compare.dateA')}>
        <Select value={data?.dateA ?? ''} onChange={(event) => setDateA(event.target.value || null)} options={options} placeholder="–" />
      </Field>
      <Field label={t('compare.dateB')}>
        <Select value={data?.dateB ?? ''} onChange={(event) => setDateB(event.target.value || null)} options={options} placeholder="–" />
      </Field>
    </div>
    {compare.isPending && <LoadingLine label={t('common:state.loading')} />}
    {compare.error && <EmptyState error icon="alert" title={labErrorMessage(compare.error, t)} />}
    {data && data.dates.length < 2 && <EmptyState compact icon="flask" title={t('compare.tooFew')} />}
    {data && data.rows.length > 0 && <Table<CompareRow> caption={t('compare.title')} dense stickyFirst rows={data.rows} rowKey={(row) => row.key}
      columns={[
        { key: 'name', header: t('matrix.parameter'), render: (row) => <span>{row.name} {unitLabel(row.unit) && <small className="muted">{unitLabel(row.unit)}</small>}</span> },
        { key: 'a', header: data.dateA ? formatDate(data.dateA) : 'A', numeric: true, render: (row) => <CellValue cell={row.a} row={row} onPick={onPick} /> },
        { key: 'b', header: data.dateB ? formatDate(data.dateB) : 'B', numeric: true, render: (row) => <CellValue cell={row.b} row={row} onPick={onPick} /> },
        { key: 'delta', header: t('compare.delta'), numeric: true, render: (row) => row.delta === null ? '–' : formatDelta(row.delta, row.decimals) },
      ]} />}
  </section>
}

function SeriesCard({ item, start, end, selectedId, onPick }: { item: ComparisonSeries; start: string; end: string; selectedId?: string; onPick: (point: ComparisonPoint, tab: 'details' | 'source') => void }) {
  const { t } = useTranslation('labs')
  const points = item.points
  const first = points[0]
  const last = points.at(-1)
  const exact = comparablePoints(points, item.unit)
  const change = periodChange(points)
  function summary(label: string, point: ComparisonPoint | undefined) {
    return <div className="lab-compare-stat">
      <span className="tiny muted">{label}</span>
      {point ? <>
        <button type="button" className="lab-compare-value" aria-label={`${label}: ${item.row.name}, ${formatDate(point.date)}, ${formatValueWithUnit(point, item.decimals)}`} onClick={() => onPick(point, 'details')}>
          {formatValueWithUnit(point, item.decimals)} <FlagChip flag={point.out} />
        </button>
        <time className="tiny muted" dateTime={point.date}>{formatDate(point.date)}</time>
      </> : <span>–</span>}
    </div>
  }
  return <article className="lab-compare-card lab-compare-series">
    <header className="lab-compare-cardhead">
      <div><h3>{item.row.name}</h3><span className="tiny muted">{t(`panels.${item.row.panel}`, { defaultValue: item.row.panel })} · {points.length} {t('compare.count')}</span></div>
      {item.row.code && <Link className="text-btn small" to={`/labs/${encodeURIComponent(item.row.code)}`}>{t('details.openTrend')}</Link>}
    </header>
    <div className="lab-compare-stats">
      {summary(t('compare.first'), first)}
      {summary(t('compare.last'), last)}
      <div className="lab-compare-stat"><span className="tiny muted">{t('compare.change')}</span><strong className="num">{change !== null ? `${formatDelta(change, item.decimals)} ${unitLabel(first?.unit)}`.trim() : '–'}</strong>{change === null && <span className="tiny muted">{t('compare.none')}</span>}</div>
    </div>
    {points.length === 0 ? <p className="small muted">{t('compare.unavailable')}</p> : <>
      {exact.length ? <AlignedCompareChart item={item} start={start} end={end} selectedId={selectedId} onPick={(point) => onPick(point, 'source')} /> : <p className="small muted">{t('compare.noNumeric')}</p>}
      {exact.length !== 0 && exact.length !== points.length && <p className="tiny muted">{t('compare.mixed')}</p>}
      {item.row.kind === 'unmapped' && <p className="tiny muted">{t('compare.rawHint')}</p>}
      <details className="lab-compare-measurements"><summary>{t('compare.values')} ({points.length})</summary>
        <Table<ComparisonPoint> caption={t('trend.tableCaption', { name: item.row.name })} dense rows={[...points].reverse()} rowKey={(p) => p.observationId} selectedKey={selectedId} onRowClick={(p) => onPick(p, 'details')}
          columns={[
            { key: 'date', header: t('details.date'), render: (point) => formatDate(point.date) },
            { key: 'value', header: t('details.value'), numeric: true, render: (point) => <>{formatValueWithUnit(point, item.decimals)} <FlagChip flag={point.out} /></> },
            { key: 'ref', header: t('details.reference'), render: (point) => <>{formatRange(point, item.decimals) ?? '–'}<br/><span className="tiny muted">{t(referenceMessage[referenceStatus(point)])}</span></> },
            { key: 'lab', header: t('details.lab'), render: (point) => point.labName ?? '–' },
          ]} />
      </details>
    </>}
  </article>
}

export default function ComparePage() {
  const { person } = useActivePerson()
  const { t } = useTranslation('labs')
  return person ? <CompareWorkspace person={person} key={person.id} /> : <EmptyState icon="users" title={t('noPerson')} />
}

function CompareWorkspace({ person }: { person: Person }) {
  const { t } = useTranslation('labs')
  const { openContext } = useLayout()
  const [mode, setMode] = useState<Mode>('trend')
  const [view, setView] = useState<'actual' | 'index'>('actual')
  const [period, setPeriod] = useState<Period>('all')
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')
  const [unitSystem, setUnitSystem] = useState<UnitSystem | null>(null)
  const [panel, setPanel] = useState('')
  const [search, setSearch] = useState('')
  const [chosenKeys, setChosenKeys] = useState<string[] | null>(null)
  const [selection, setSelection] = useState<ValueSelection | null>(null)
  const [tab, setTab] = useState('details')
  const from = period === 'custom' ? customFrom : period === 'all' ? '' : yearsAgoIso(Number(period))
  const to = period === 'custom' ? customTo : ''
  const invalid = Boolean(from && to && from > to)

  const matrix = useQuery({
    queryKey: labKeys.matrix(person.id, { unitSystem, includeDerived: false }),
    queryFn: () => unwrap(api.GET('/api/v1/labs/matrix', { params: { query: { person_id: person.id, include_derived: false, unit_system: unitSystem ?? undefined } } })),
    enabled: mode === 'trend',
  })
  const rows = (matrix.data?.rows ?? []).filter((row) => row.kind !== 'derived' && row.cells.some((cell) => cell.observationId))
  const activeRows = rows.filter((row) => row.cells.some((cell) => withinPeriod(cell.date, from, to)))
  const countInPeriod = (row: typeof rows[number]) => row.cells.filter((cell) => withinPeriod(cell.date, from, to)).length
  const byCoverage = (a: typeof rows[number], b: typeof rows[number]) => countInPeriod(b) - countInPeriod(a) || a.sortOrder - b.sortOrder
  const defaults = [...activeRows].sort(byCoverage).slice(0, 3).map((row) => row.key)
  const chosen = chosenKeys ?? defaults
  const chosenRows = chosen.flatMap((key) => rows.filter((row) => row.key === key))
  const filterRows = activeRows.filter((row) => (!panel || row.panel === panel) && searchKey(`${row.name} ${row.code ?? ''} ${Object.values(row.names ?? {}).join(' ')}`).includes(searchKey(search)))
  const queries = useQueries({ queries: chosenRows.map((row) => ({
    queryKey: labKeys.series(person.id, row.code ?? row.key, unitSystem),
    queryFn: () => unwrap(api.GET('/api/v1/labs/series', { params: { query: { person_id: person.id, code: row.code!, unit_system: unitSystem ?? undefined } } })),
    enabled: mode === 'trend' && !invalid && row.kind === 'code' && Boolean(row.code),
  })) })
  const items = chosenRows.flatMap((row, i): ComparisonSeries[] => {
    if (row.kind === 'unmapped') return [{ row, unit: row.unit, decimals: row.decimals, points: sortedPoints(matrixPoints(row.cells), from, to) }]
    const data = queries[i]?.data
    return data && Array.isArray(data.points) ? [{ row, unit: data.unit, decimals: data.decimals, points: sortedPoints(data.points, from, to) }] : []
  })
  const dates = [...new Set((matrix.data?.dates ?? []).map(({ date }) => date).filter((date) => withinPeriod(date, from, to)))].sort()
  const start = from || dates[0] || ''
  const end = to || dates.at(-1) || ''
  const panels = [...new Set(rows.map((row) => row.panel))]
  const reportParams = new URLSearchParams({ tab: 'report' })
  if (mode === 'trend' && from && !invalid) reportParams.set('from', from)
  if (mode === 'trend' && to && !invalid) reportParams.set('to', to)
  useTheaContext({ module: 'labs', screen: 'compare', personId: person.id,
    entities: chosenRows.flatMap((row) => row.code ? [{ type: 'observation_code', id: row.code, label: row.name }] : []),
    selection: selection ? { type: 'observation', id: selection.observationId, label: selection.name } : null,
    range: invalid ? null : from || to ? { from: from || null, to: to || null } : null, viewText: t('compare.viewText'),
  })
  const pick = (value: ValueSelection, targetTab: 'details' | 'source' = 'details') => { setSelection(value); setTab(targetTab); openContext() }
  const toggle = (key: string) => setChosenKeys(chosen.includes(key) ? chosen.filter((value) => value !== key) : chosen.length < MAX_SELECTED ? [...chosen, key] : chosen)
  const anyPending = queries.some((query, i) => chosenRows[i].kind === 'code' && query.isPending)

  return <Page title={t('compare.title')} breadcrumb={<><Link to="/labs">{t('nav.title')}</Link> › <span>{t('compare.title')}</span></>}
    actions={<><PersonBadge name={person.displayName} color={person.color} />{invalid && mode === 'trend' ? <Button disabled>{t('compare.report')}</Button> : <Link className="btn" to={`/labs?${reportParams}`}>{t('compare.report')}</Link>}</>}>
    <div className="lab-compare-workspace stack">
      <AreaNavButton>{t('nav.chooseView')}</AreaNavButton>
      <div className="lab-compare-header">
        <div><h2>{t('compare.workspaceTitle')}</h2><p className="muted">{t('compare.intro')}</p></div>
        <Seg<Mode> label={t('compare.mode')} value={mode} onChange={setMode} options={[{ value: 'trend', label: t('compare.trendMode') }, { value: 'pair', label: t('compare.pairMode') }]} />
      </div>
      <div className="lab-compare-controls">
        {mode === 'trend' && <Seg<Period> label={t('matrix.range')} value={period} onChange={setPeriod} options={[{ value: 'all', label: t('range.all') }, { value: '1', label: t('range.1') }, { value: '5', label: t('range.5') }, { value: 'custom', label: t('compare.custom') }]} />}
        {mode === 'trend' && period === 'custom' && <div className="row wrap lab-compare-dates"><Field label={t('compare.from')}><DateInput value={customFrom} onValueChange={(date) => setCustomFrom(date ?? '')} /></Field><Field label={t('compare.to')}><DateInput value={customTo} onValueChange={(date) => setCustomTo(date ?? '')} /></Field></div>}
        <Seg<UnitSystem> label={t('units.system')} value={unitSystem ?? matrix.data?.unitSystem ?? 'conventional'} onChange={setUnitSystem} options={[{ value: 'conventional', label: t('units.conventional') }, { value: 'si', label: t('units.si') }]} />
      </div>
      {mode === 'pair' ? <PairComparison person={person} unitSystem={unitSystem} onPick={pick} /> : invalid ? <p role="alert" className="field-error">{t('compare.invalidDates')}</p> : <>
        {matrix.isPending && <LoadingLine label={t('common:state.loading')} />}
        {matrix.isError && <EmptyState error icon="alert" title={labErrorMessage(matrix.error, t)} />}
        {matrix.isSuccess && rows.length === 0 && <EmptyState icon="flask" title={t('compare.noParameters')} />}
        {matrix.isSuccess && rows.length > 0 && <div className="lab-compare-body">
          <aside className="lab-compare-card lab-compare-picker stack">
            <h3>{t('compare.selection')}</h3>
            <Field label={t('compare.panel')}><Select options={[{ value: '', label: t('compare.allPanels') }, ...panels.map((id) => ({ value: id, label: t(`panels.${id}`, { defaultValue: id }) }))]} value={panel} onChange={(event) => setPanel(event.target.value)} /></Field>
            <Field label={t('compare.search')}><Input type="search" value={search} onChange={(event) => setSearch(event.target.value)} /></Field>
            <Button size="small" disabled={filterRows.length === 0} onClick={() => setChosenKeys([...filterRows].sort(byCoverage).slice(0, MAX_SELECTED).map((row) => row.key))}>{t('compare.pickGroup')}</Button>
            <span className="small muted">{t('compare.selected', { count: chosenRows.length, max: MAX_SELECTED })}</span>
            <div className="lab-compare-selected">{chosenRows.map((row) => <button className="lab-compare-tag" key={row.key} type="button" onClick={() => toggle(row.key)} aria-label={`${t('compare.closeSelection')}: ${row.name}`}>{row.name} <span aria-hidden="true">×</span></button>)}</div>
            <div className="lab-compare-options">{filterRows.map((row) => <label key={row.key} className="lab-compare-option"><input type="checkbox" checked={chosen.includes(row.key)} onChange={() => toggle(row.key)} disabled={!chosen.includes(row.key) && chosenRows.length >= MAX_SELECTED} /><span><strong>{row.name}</strong><small className="muted">{unitLabel(row.unit)} · {countInPeriod(row)} {t('compare.days')}</small></span></label>)}</div>
            {filterRows.length === 0 && <p className="small muted">{t('compare.noParameters')}</p>}
            <p className="tiny muted">{t('compare.chooseHint')}</p>
          </aside>
          <div className="lab-compare-content stack">
            <div className="lab-compare-coverage"><strong>{dates.length} {t('compare.days')}</strong><span className="muted small">{dates[0] && `${formatDate(dates[0])} – ${formatDate(dates.at(-1)!)}`}</span><Seg<'actual' | 'index'> label={t('compare.chartMode')} value={view} onChange={setView} options={[{ value: 'actual', label: t('compare.actual') }, { value: 'index', label: t('compare.index') }]} /></div>
            <p className="small muted">{t('compare.chartHint')}</p>
            {chosenRows.length === 0 && <EmptyState compact title={t('compare.noCharts')} icon="activity" />}
            {anyPending && <LoadingLine label={t('common:state.loading')} />}
            {queries.map((query, i) => query.isError && <EmptyState compact key={chosenRows[i].key} error title={`${chosenRows[i].name}: ${labErrorMessage(query.error, t)}`} />)}
            {view === 'index' && <IndexCompareChart items={items} start={start} end={end} selectedId={selection?.observationId} onPick={(item, point) => pick(selectPoint({ ...item.row, decimals: item.decimals }, point), 'source')} />}
            <div className="lab-compare-grid">
              {items.map((item) => <SeriesCard key={item.row.key} item={item} start={start} end={end} selectedId={selection?.observationId} onPick={(point, targetTab) => pick(selectPoint({ ...item.row, decimals: item.decimals }, point), targetTab)} />)}
            </div>
          </div>
        </div>}
      </>}
    </div>
    {selection && <ContextPanel initiallyOpen={false} selectionKey={selection.observationId} active={tab} onActiveChange={setTab} tabs={[
      { id: 'details', content: <ValueDetails selection={selection} canWrite={person.canWrite} /> },
      { id: 'source', content: <SourceView documentId={selection.documentId} pageNo={selection.pageNo} labName={selection.labName} /> },
      { id: 'notes', content: <NotesPanel targetType="observation" targetId={selection.observationId} canWrite={person.canWrite} /> },
    ]} />}
  </Page>
}
