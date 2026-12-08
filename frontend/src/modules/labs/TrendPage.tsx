/**
 * Trend of one lab code (docs/design.md §3 "Verlauf"): chart with the lab's printed reference band, range
 * `.seg` (1 J · 5 J · Alle), unit system switch, value table below. Click on a point/row -> Quelle.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useParams, useSearchParams } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, EmptyState, LoadingLine, Table } from '@/core/ui'
import { labErrorMessage, labKeys, type SeriesPoint, type UnitSystem } from './api'
import { LabOverviewLink } from './LabNav'
import { FlagChip, Seg, SourceView } from './components/bits'
import { ValueDetails, type ValueSelection } from './components/Details'
import { TrendChart } from './components/TrendChart'
import { useLabContextPanel } from './components/useLabContextPanel'
import { formatRange, formatValue, formatValueWithUnit, referenceStatus, unitLabel, yearsAgoIso } from './units'
import './labs.css'

type Range = '1' | '5' | 'all'

export default function TrendPage() {
  const { t, i18n } = useTranslation('labs')
  const { code = '' } = useParams()
  const { state: routeState } = useLocation()
  const { person, personId } = useActivePerson()
  const [unitSystem, setUnitSystem] = useState<UnitSystem | null>(null)
  const [range, setRange] = useState<Range>('all')
  const [params, setParams] = useSearchParams()
  const selectedId = params.get('observation')
  const linkedId = useRef(selectedId)
  const context = useLabContextPanel()
  const [tab, setTab] = useState('details')
  const lang = i18n.language === 'en' ? 'en' : 'de'

  const series = useQuery({
    queryKey: labKeys.series(personId ?? '', code, unitSystem),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/labs/series', {
          params: { query: { person_id: personId!, code, unit_system: unitSystem ?? undefined } },
        }),
      ),
    enabled: personId !== null && code !== '',
  })
  const data = series.data
  const name = data ? (data.code.names[lang] ?? data.code.names.de ?? code) : code
  const minDate = range === 'all' ? null : yearsAgoIso(Number(range))
  const points = useMemo(() => (data?.points ?? []).filter((p) => !minDate || p.date >= minDate), [data, minDate])
  const selected = data?.points.find((p) => p.observationId === selectedId) ?? null
  useEffect(() => {
    if (context.ready && selected && selected.observationId === linkedId.current) {
      linkedId.current = null
      context.open()
    }
  }, [context, selected])
  const first = data?.points[0]
  const latest = data?.points.at(-1)
  const chartPoints = points.filter((p) => p.valueNum !== null && p.unit === data?.unit)
  const mixedUnits = points.some((p) => p.valueNum !== null && p.unit !== data?.unit)
  const decimals = data?.decimals ?? data?.code.decimals ?? null

  useTheaContext({
    module: 'labs',
    screen: 'trend',
    personId,
    entities: code ? [{ type: 'observation_code', id: code, label: name }] : [],
    selection: selected ? { type: 'observation', id: selected.observationId, label: formatDate(selected.date) } : null,
    range: minDate ? { from: minDate, to: null } : null,
    viewText: t('trend.viewText', { name }),
  })

  if (!person || !personId) return <EmptyState icon="users" title={t('noPerson')} />

  const selection: ValueSelection | null = selected
    ? {
        kind: 'value',
        observationId: selected.observationId,
        name,
        code,
        date: selected.date,
        valueNum: selected.valueNum,
        comparator: selected.comparator,
        valueText: selected.valueText,
        unit: selected.unit,
        refLow: selected.refLow,
        refHigh: selected.refHigh,
        refText: selected.refText,
        refComparator: selected.refComparator,
        referenceStatus: selected.referenceStatus,
        labFlag: selected.labFlag,
        out: selected.out,
        labName: selected.labName,
        documentId: selected.documentId,
        pageNo: selected.pageNo,
        converted: selected.converted,
        decimals,
      }
    : null
  const pick = (id: string, contextTab: 'details' | 'source') => {
    const next = new URLSearchParams(params)
    next.set('observation', id)
    setParams(next, { replace: true, state: routeState })
    setTab(contextTab)
    context.open()
  }

  return (
    <Page
      title={name}
      breadcrumb={
        <>
          <LabOverviewLink>{t('nav.title')}</LabOverviewLink> › <span>{t('trend.title')}</span>
        </>
      }
    >
      {first && latest && (
        <section className="lab-history" aria-label={t('trend.timelineSummary')}>
          <HistoryMeasurement label={t('trend.baseline')} point={first} decimals={decimals} onSelect={pick} />
          {first.observationId !== latest.observationId && (
            <HistoryMeasurement label={t('trend.latest')} point={latest} decimals={decimals} onSelect={pick} />
          )}
        </section>
      )}
      <div className="toolbar">
        <Seg<Range>
          label={t('matrix.range')}
          value={range}
          onChange={setRange}
          options={[
            { value: '1', label: t('range.1') },
            { value: '5', label: t('range.5') },
            { value: 'all', label: t('range.all') },
          ]}
        />
        {data && data.availableSystems.length > 0 && (
          <Seg<UnitSystem>
            label={t('units.system')}
            value={unitSystem ?? data.unitSystem}
            onChange={setUnitSystem}
            options={[
              { value: 'conventional', label: t('units.conventional') },
              { value: 'si', label: t('units.si') },
            ]}
          />
        )}
      </div>
      {series.isPending && <LoadingLine label={t('common:state.loading')} />}
      {series.error && <EmptyState error icon="alert" title={labErrorMessage(series.error, t)} />}
      {data && data.unverifiedCount > 0 && (
        <p className="note-strip ki">
          <span>{t('trend.unverified', { count: data.unverifiedCount })}</span>
        </p>
      )}
      {data && points.length === 0 && <EmptyState compact icon="activity" title={t('trend.empty')} />}
      {data && points.length > 0 && (
        <>
          {mixedUnits && <p className="tiny muted">{t('trend.chartUnits')}</p>}
          {chartPoints.length > 0 && (
            <div className="lab-chart-wrap">
              <TrendChart
                points={chartPoints.map((point) => ({ ...point, id: point.observationId }))}
                name={name}
                unitLabel={unitLabel(data.unit)}
                decimals={decimals}
                selectedId={selectedId}
                onSelect={(id) => pick(id, 'source')}
              />
            </div>
          )}
          <Table<SeriesPoint>
            caption={t('trend.tableCaption', { name })}
            dense
            rows={[...points].reverse()}
            rowKey={(p) => p.observationId}
            selectedKey={selectedId}
            onRowClick={(p) => pick(p.observationId, 'details')}
            columns={[
              { key: 'date', header: t('details.date'), render: (p) => formatDate(p.date) },
              {
                key: 'value',
                header: `${t('details.value')}${unitLabel(data.unit) ? ` (${unitLabel(data.unit)})` : ''}`,
                numeric: true,
                render: (p) => (
                  <span className={p.out ? 'lab-out' : undefined}>
                    {formatValue(p, decimals)}
                    {p.valueNum !== null && p.unit !== data.unit && <small className="lab-cell-unit"> {unitLabel(p.unit) || p.unit || t('units.unspecified')}</small>}
                    <FlagChip flag={p.out} />
                  </span>
                ),
              },
              { key: 'reference', header: t('details.reference'), render: (p) => formatRange(p, decimals) ?? '–' },
              { key: 'position', header: t('details.position'), render: (p) => t(`position.${referenceStatus(p)}`) },
              { key: 'lab', header: t('details.lab'), render: (p) => p.labName ?? '–' },
              {
                key: 'raw',
                header: t('details.printed'),
                render: (p) => (
                  <span className="muted">
                    {[p.rawValue, p.rawUnit].filter(Boolean).join(' ') || '–'}
                    {p.converted && (
                      <Badge tone="neutral" className="lab-converted">
                        {t('details.convertedShort')}
                      </Badge>
                    )}
                  </span>
                ),
              },
            ]}
          />
        </>
      )}
      {(context.docked || selection) && <ContextPanel
        openOnPhone={selected !== null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          {
            id: 'details',
            content: selection ? <ValueDetails selection={selection} showTrendLink={false} canWrite={person.canWrite} /> : <p className="muted small">{t('trend.pick')}</p>,
          },
          {
            id: 'source',
            content: selection ? (
              <SourceView documentId={selection.documentId} pageNo={selection.pageNo} labName={selection.labName} />
            ) : (
              <p className="muted small">{t('trend.pick')}</p>
            ),
          },
          {
            id: 'notes',
            content: selection ? (
              <NotesPanel targetType="observation" targetId={selection.observationId} canWrite={person.canWrite} />
            ) : (
              <p className="muted small">{t('notes.pick')}</p>
            ),
          },
        ]}
      />}
    </Page>
  )
}

function HistoryMeasurement({ label, point, decimals, onSelect }: {
  label: string
  point: SeriesPoint
  decimals: number | null
  onSelect: (id: string, tab: 'details') => void
}) {
  const { t } = useTranslation('labs')
  const date = formatDate(point.date)
  const range = formatRange(point, decimals)
  const value = formatValueWithUnit(point, decimals)
  return (
    <div className="lab-history-item">
      <div className="lab-history-label">{label} <time dateTime={point.date}>{date}</time></div>
      <button
        type="button"
        className="lab-history-value"
        onClick={() => onSelect(point.observationId, 'details')}
        aria-label={t('trend.measurementDetails', { label, date, value })}
      >
        {value}
      </button>
      <div className="lab-history-range">
        <span>{t(`position.${referenceStatus(point)}`)}</span>
        {range && <span>{t('matrix.referenceValue', { range })}</span>}
      </div>
    </div>
  )
}
