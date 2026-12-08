/**
 * Per-type page (docs/design.md §3 "Verlauf"): chart with range and aggregation (day/week/month), value
 * table below, right sidebar Details · Quelle · Notizen. Clicking a chart point selects the table row.
 * Single types can be compared with other persons (person colours).
 */
import type { TFunction } from 'i18next'
import { useQueries, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { formatDateTime, formatNumber } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Checkbox, EmptyState, LoadingLine, Panel, PersonBadge, Table, type Column } from '@/core/ui'
import {
  getMeasurement,
  getSeries,
  isVitalSlug,
  listMeasurements,
  vitalsError,
  vitalsKeys,
  type Bucket,
  type Measurement,
  type VitalSlug,
} from './api'
import { formatValue, measurementText, rangeStart, sourceLabel, TYPE_UNIT } from './format'
import { MeasurementDetails, MeasurementSource } from './MeasurementPanels'
import { SHEETS } from './QuickSheets'
import { VitalsChart } from './VitalsChart'
import './vitals.css'

const PAGE_SIZE = 50
const RANGES: Array<{ id: string; days: number | null }> = [
  { id: '30', days: 30 },
  { id: '90', days: 90 },
  { id: '365', days: 365 },
  { id: 'all', days: null },
]
const BUCKETS: Bucket[] = ['raw', 'day', 'week', 'month']
const PRIMARY_CODE: Record<VitalSlug, string> = {
  bp: 'bp_systolic',
  pulse: 'heart_rate',
  resting_pulse: 'heart_rate_resting',
  temperature: 'body_temperature',
  weight: 'body_weight',
  spo2: 'oxygen_saturation',
  respiratory_rate: 'respiratory_rate',
  height: 'body_height',
  bmi: 'bmi',
}

function columnsFor(slug: VitalSlug, t: TFunction): Column<Measurement>[] {
  const at: Column<Measurement> = { key: 'at', header: t('fields.at'), render: (m) => formatDateTime(m.at) }
  const source: Column<Measurement> = { key: 'source', header: t('fields.source'), render: (m) => <span className="small muted">{sourceLabel(m.source, t)}</span> }
  const note: Column<Measurement> = { key: 'note', header: t('fields.note'), render: (m) => <span className="small vit-note-cell">{m.note ?? ''}</span> }
  if (slug === 'bp') {
    return [
      at,
      { key: 'systolic', header: `${t('components.sysShort')} (mmHg)`, numeric: true, render: (m) => formatValue(m.values.systolic, 'bp') },
      { key: 'diastolic', header: `${t('components.diaShort')} (mmHg)`, numeric: true, render: (m) => formatValue(m.values.diastolic, 'bp') },
      { key: 'pulse', header: `${t('components.pulse')} (/min)`, numeric: true, render: (m) => formatValue(m.values.pulse, 'pulse') },
      source,
      note,
    ]
  }
  return [at, { key: 'value', header: `${t(`types.${slug}`)} (${TYPE_UNIT[slug]})`, numeric: true, render: (m) => formatValue(m.values.value, slug) }, source, note]
}

export default function TypePage() {
  const { t } = useTranslation('vitals')
  const { type } = useParams()
  const slug: VitalSlug = isVitalSlug(type) ? type : 'bp'
  const { person, persons } = useActivePerson()
  const personId = person?.id ?? null
  const [params, setParams] = useSearchParams()
  const [range, setRange] = useState('90')
  const [bucket, setBucket] = useState<Bucket>('raw')
  const [pages, setPages] = useState(1)
  const [compare, setCompare] = useState<string[]>([])
  const [sheetOpen, setSheetOpen] = useState(false)
  const selectedId = params.get('m')
  const days = RANGES.find((r) => r.id === range)?.days ?? null
  const from = rangeStart(days)

  useEffect(() => {
    setPages(1)
    setCompare([])
  }, [slug, personId])

  const series = useQuery({
    queryKey: vitalsKeys.series(personId ?? '', slug, bucket, from),
    queryFn: () => getSeries(personId!, slug, bucket, from),
    enabled: personId !== null,
  })
  const others = persons.filter((p) => p.id !== personId)
  const compareSeries = useQueries({
    queries: compare
      .filter((id) => others.some((p) => p.id === id))
      .map((id) => ({ queryKey: vitalsKeys.series(id, slug, bucket, from), queryFn: () => getSeries(id, slug, bucket, from) })),
  })
  const table = useQuery({
    queryKey: vitalsKeys.measurements(personId ?? '', slug, pages),
    queryFn: () => listMeasurements(personId!, slug, PAGE_SIZE * pages, 0),
    enabled: personId !== null,
  })
  const rows = useMemo(() => table.data?.items ?? [], [table.data])
  const inTable = rows.find((m) => m.id === selectedId) ?? null
  const fetched = useQuery({
    queryKey: vitalsKeys.measurement(selectedId ?? ''),
    queryFn: () => getMeasurement(selectedId!),
    enabled: Boolean(selectedId) && !inTable && !table.isPending,
  })
  const selected = inTable ?? (fetched.data && fetched.data.personId === personId ? fetched.data : null)
  const select = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('m', id)
    else next.delete('m')
    setParams(next, { replace: true })
  }

  const typeName = t(`types.${slug}`)
  useTheaContext({
    module: 'vitals',
    screen: 'trend',
    personId,
    entities: [{ type: 'observation_code', id: PRIMARY_CODE[slug], label: typeName }],
    selection: selected ? { type: 'vital_measurement', id: selected.id, label: `${typeName} ${formatDateTime(selected.at)}` } : null,
    range: from ? { from, to: null } : null,
    viewText: `${t('nav.title')} › ${typeName}`,
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const Sheet = SHEETS[slug]
  const canWrite = person.canWrite ?? false
  const compareInputs = compareSeries
    .map((q, index) => {
      const id = compare.filter((c) => others.some((p) => p.id === c))[index]
      const other = others.find((p) => p.id === id)
      return q.data && other ? { label: other.displayName, series: q.data, color: other.color } : null
    })
    .filter((x): x is NonNullable<typeof x> => x !== null)

  return (
    <Page
      title={typeName}
      breadcrumb={
        <>
          <Link to="/vitals">{t('nav.title')}</Link> › {typeName}
        </>
      }
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {canWrite && (
            <Button variant="primary" icon="plus" onClick={() => setSheetOpen(true)}>
              {t('actions.capture')}
            </Button>
          )}
        </>
      }
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      <div className="toolbar vit-toolbar">
        <div className="seg" role="group" aria-label={t('chart.range')}>
          {RANGES.map((r) => (
            <button key={r.id} type="button" aria-pressed={range === r.id} onClick={() => setRange(r.id)}>
              {t(`chart.ranges.${r.id}`)}
            </button>
          ))}
        </div>
        <div className="seg" role="group" aria-label={t('chart.bucket')}>
          {BUCKETS.map((b) => (
            <button key={b} type="button" aria-pressed={bucket === b} onClick={() => setBucket(b)}>
              {t(`chart.buckets.${b}`)}
            </button>
          ))}
        </div>
      </div>
      {slug !== 'bp' && others.length > 0 && (
        <fieldset className="plain-fieldset vit-compare">
          <legend className="eyebrow">{t('chart.compare')}</legend>
          {others.map((other) => (
            <Checkbox
              key={other.id}
              label={other.displayName}
              checked={compare.includes(other.id)}
              onChange={(e) => setCompare(e.target.checked ? [...compare, other.id] : compare.filter((id) => id !== other.id))}
            />
          ))}
        </fieldset>
      )}

      <Panel className="vit-chart-panel">
        {series.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : series.error ? (
          <EmptyState compact error icon="info" title={vitalsError(series.error, t)} />
        ) : series.data ? (
          <>
            <VitalsChart
              type={slug}
              bucket={bucket}
              main={{ label: person.displayName, series: series.data, color: person.color }}
              compare={slug === 'bp' ? [] : compareInputs}
              selectedId={selectedId}
              onSelect={(id) => select(id)}
            />
            {series.data.truncated && <p className="tiny muted">{t('chart.truncated')}</p>}
          </>
        ) : null}
      </Panel>

      <section className="vit-table">
        <h2 className="vit-section-title">
          {t('table.title')} <span className="muted small">{t('table.count', { count: table.data?.total ?? 0 })}</span>
        </h2>
        {table.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : (
          <Table<Measurement>
            caption={t('table.title')}
            rows={rows}
            rowKey={(m) => m.id}
            selectedKey={selectedId}
            onRowClick={(m) => select(m.id)}
            dense
            empty={
              <EmptyState
                compact
                icon="activity"
                title={t('table.empty', { type: typeName })}
                action={
                  canWrite ? (
                    <Button variant="primary" onClick={() => setSheetOpen(true)}>
                      {t('actions.captureFirst')}
                    </Button>
                  ) : undefined
                }
              />
            }
            columns={columnsFor(slug, t)}
          />
        )}
        {table.data && rows.length < table.data.total && (
          <Button size="small" onClick={() => setPages(pages + 1)}>
            {t('table.more', { count: Math.min(PAGE_SIZE, table.data.total - rows.length) })}
          </Button>
        )}
      </section>

      <ContextPanel
        openOnPhone={selected !== null}
        tabs={[
          {
            id: 'details',
            content: selected ? (
              <MeasurementDetails key={selected.id} measurement={selected} canWrite={canWrite} onDeleted={() => select(null)} />
            ) : (
              <TypeSummary slug={slug} total={table.data?.total ?? 0} latest={rows[0] ?? null} />
            ),
          },
          {
            id: 'source',
            content: selected ? <MeasurementSource measurement={selected} /> : <p className="muted small">{t('details.selectHint')}</p>,
          },
          {
            id: 'notes',
            content: selected ? (
              <NotesPanel targetType="vital_measurement" targetId={selected.id} canWrite={canWrite} />
            ) : (
              <p className="muted small">{t('details.selectHint')}</p>
            ),
          },
        ]}
      />
      {sheetOpen && <Sheet personId={person.id} onClose={() => setSheetOpen(false)} />}
    </Page>
  )
}

function TypeSummary({ slug, total, latest }: { slug: VitalSlug; total: number; latest: Measurement | null }) {
  const { t } = useTranslation('vitals')
  return (
    <div className="stack">
      <p className="small">{t('details.summary', { count: total, type: t(`types.${slug}`) })}</p>
      {latest && (
        <p className="small">
          {t('details.latest')}: <strong className="num">{measurementText(latest, t)}</strong> · {formatDateTime(latest.at)}
        </p>
      )}
      <p className="muted small">{t('details.selectHint')}</p>
      <p className="tiny muted">{t('details.noThresholds', { n: formatNumber(total) })}</p>
    </div>
  )
}
