/** Trend of a derived marker (computed on the fly from same-day values; formula + literature, no targets). */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { api, unwrap, type Schemas } from '@/core/api'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { EmptyState, LoadingLine, Table } from '@/core/ui'
import { labErrorMessage, labKeys, useLabCatalog } from './api'
import { LabOverviewLink } from './LabNav'
import { MarkerInfo } from './components/Details'
import { TrendChart } from './components/TrendChart'
import { formatLabNumber, unitLabel } from './units'
import './labs.css'

type DerivedPoint = Schemas['DerivedPoint']

export default function DerivedTrendPage() {
  const { t, i18n } = useTranslation('labs')
  const { markerId = '' } = useParams()
  const { person, personId } = useActivePerson()
  const catalog = useLabCatalog()
  const [selected, setSelected] = useState<string | null>(null)
  const lang = i18n.language === 'en' ? 'en' : 'de'

  const series = useQuery({
    queryKey: labKeys.derived(personId ?? '', markerId),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/labs/derived/{marker_id}/series', {
          params: { path: { marker_id: markerId }, query: { person_id: personId! } },
        }),
      ),
    enabled: personId !== null && markerId !== '',
  })
  const marker = series.data?.marker
  const name = marker ? (marker.names[lang] ?? marker.names.de ?? markerId) : markerId
  const codes = catalog.data?.codes ?? []
  const nameOf = (id: string) => codes.find((c) => c.id === id)?.names[lang] ?? id

  useTheaContext({
    module: 'labs',
    screen: 'trend',
    personId,
    entities: markerId ? [{ type: 'lab_marker', id: markerId, label: name }] : [],
    viewText: t('trend.viewText', { name }),
  })

  if (!person || !personId) return <EmptyState icon="users" title={t('noPerson')} />
  const points = series.data?.points ?? []

  return (
    <Page
      title={name}
      breadcrumb={
        <>
          <LabOverviewLink>{t('nav.title')}</LabOverviewLink> › <span>{t('derived.title')}</span>
        </>
      }
    >
      {series.isPending && <LoadingLine label={t('common:state.loading')} />}
      {series.error && <EmptyState error icon="alert" title={labErrorMessage(series.error, t)} />}
      {series.data && points.length === 0 && <EmptyState compact icon="activity" title={t('derived.empty')} text={t('derived.emptyText')} />}
      {series.data && points.length > 0 && marker && (
        <>
          <div className="lab-chart-wrap">
            <TrendChart
              points={points.map((p) => ({ id: p.date, date: p.date, valueNum: p.valueNum, refLow: null, refHigh: null, referenceStatus: 'no_reference' }))}
              name={name}
              unitLabel={unitLabel(marker.unit)}
              decimals={marker.decimals}
              selectedId={selected}
              onSelect={setSelected}
            />
          </div>
          <Table<DerivedPoint>
            caption={t('trend.tableCaption', { name })}
            dense
            rows={[...points].reverse()}
            rowKey={(p) => p.date}
            selectedKey={selected}
            onRowClick={(p) => setSelected(p.date)}
            columns={[
              { key: 'date', header: t('details.date'), render: (p) => formatDate(p.date) },
              { key: 'value', header: t('details.value'), numeric: true, render: (p) => formatLabNumber(p.valueNum, marker.decimals) },
              {
                key: 'inputs',
                header: t('derived.inputs'),
                render: (p) =>
                  p.inputs.map((i) => `${nameOf(i.code)} ${formatLabNumber(i.valueNum)}${i.unit ? ` ${unitLabel(i.unit)}` : ''}`).join(' · '),
              },
            ]}
          />
        </>
      )}
      <ContextPanel tabs={[{ id: 'details', content: marker ? <MarkerInfo marker={marker} codes={codes} /> : <p className="muted small">{t('common:state.loading')}</p> }]} />
    </Page>
  )
}
