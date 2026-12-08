/** Compare two collection dates side by side. The difference is plain arithmetic, no judgement or colour. */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { EmptyState, Field, LoadingLine, Select, Table } from '@/core/ui'
import { labErrorMessage, labKeys, type CompareRow, type MatrixCell } from './api'
import { FlagChip } from './components/bits'
import { formatDelta, formatValue, unitLabel } from './units'
import './labs.css'

function CellValue({ cell, row }: { cell: MatrixCell | null; row: CompareRow }) {
  if (!cell) return <span className="muted">–</span>
  return (
    <span className={cell.out ? 'lab-out' : undefined}>
      {formatValue(cell, row.decimals)}
      {cell.unit && row.unit && cell.unit !== row.unit && <small className="lab-cell-unit"> {unitLabel(cell.unit)}</small>}
      <FlagChip flag={cell.out} />
    </span>
  )
}

export default function ComparePage() {
  const { t } = useTranslation('labs')
  const { person, personId } = useActivePerson()
  const [dateA, setDateA] = useState<string | null>(null)
  const [dateB, setDateB] = useState<string | null>(null)

  const compare = useQuery({
    queryKey: labKeys.compare(personId ?? '', dateA, dateB),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/labs/compare', {
          params: { query: { person_id: personId!, date_a: dateA ?? undefined, date_b: dateB ?? undefined } },
        }),
      ),
    enabled: personId !== null,
  })
  const data = compare.data

  useTheaContext({
    module: 'labs',
    screen: 'compare',
    personId,
    entities: (data?.rows ?? [])
      .filter((r) => r.kind === 'code' && r.code)
      .slice(0, 50)
      .map((r) => ({ type: 'observation_code', id: r.code as string, label: r.name })),
    range: data?.dateA || data?.dateB ? { from: data?.dateA ?? null, to: data?.dateB ?? null } : null,
    viewText: t('compare.viewText'),
  })

  if (!person || !personId) return <EmptyState icon="users" title={t('noPerson')} />
  const options = (data?.dates ?? []).map((d) => ({ value: d, label: formatDate(d) }))

  return (
    <Page
      title={t('compare.title')}
      breadcrumb={
        <>
          <Link to="/labs">{t('nav.title')}</Link> › <span>{t('compare.title')}</span>
        </>
      }
    >
      <div className="toolbar lab-compare-pick">
        <Field label={t('compare.dateA')}>
          <Select value={data?.dateA ?? ''} onChange={(e) => setDateA(e.target.value || null)} options={options} placeholder="–" />
        </Field>
        <Field label={t('compare.dateB')}>
          <Select value={data?.dateB ?? ''} onChange={(e) => setDateB(e.target.value || null)} options={options} placeholder="–" />
        </Field>
      </div>
      {compare.isPending && <LoadingLine label={t('common:state.loading')} />}
      {compare.error && <EmptyState error icon="alert" title={labErrorMessage(compare.error, t)} />}
      {data && data.dates.length < 2 && <EmptyState compact icon="flask" title={t('compare.tooFew')} />}
      {data && data.rows.length > 0 && (
        <Table<CompareRow>
          caption={t('compare.title')}
          dense
          stickyFirst
          rows={data.rows}
          rowKey={(r) => r.key}
          columns={[
            {
              key: 'name',
              header: t('matrix.parameter'),
              render: (r) => (
                <span>
                  {r.name}
                  {unitLabel(r.unit) && <small className="muted"> {unitLabel(r.unit)}</small>}
                </span>
              ),
            },
            { key: 'a', header: data.dateA ? formatDate(data.dateA) : 'A', numeric: true, render: (r) => <CellValue cell={r.a} row={r} /> },
            { key: 'b', header: data.dateB ? formatDate(data.dateB) : 'B', numeric: true, render: (r) => <CellValue cell={r.b} row={r} /> },
            { key: 'delta', header: t('compare.delta'), numeric: true, render: (r) => (r.delta === null ? '–' : formatDelta(r.delta, r.decimals)) },
          ]}
        />
      )}
    </Page>
  )
}
