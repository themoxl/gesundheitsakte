/** Vitals overview: one card per type with the latest measurement (value, time, count). No judgement. */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, formatDateTime, todayIso } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, LoadingLine, PersonBadge } from '@/core/ui'
import { getOverview, getSeries, vitalsError, vitalsKeys, type TypeOverview, type VitalSlug } from './api'
import { describe, measuredDays, primaryPoints } from './analytics'
import { formatAgo, formatValue, measurementValue, rangeStart, TYPE_UNIT } from './format'
import { SHEETS } from './QuickSheets'
import { VITAL_GROUPS, vitalIcons } from './TypeNav'
import { displayAverage, VitalMiniChart, VITAL_RANGES } from './VitalAnalytics'
import './vitals.css'

const QUICK: VitalSlug[] = ['bp', 'weight', 'temperature', 'spo2', 'pulse']

function TypeCard({ item, personId, days }: { item: TypeOverview; personId: string; days: number }) {
  const { t } = useTranslation('vitals')
  const slug = item.type as VitalSlug
  const from = rangeStart(days)!
  const to = todayIso()
  const series = useQuery({
    queryKey: vitalsKeys.series(personId, slug, 'day', from, to),
    queryFn: () => getSeries(personId, slug, 'day', from, to),
  })
  const data = Array.isArray(series.data?.components) ? series.data : undefined
  const points = primaryPoints(data)
  const stats = describe(points)
  const average = displayAverage(data, slug)
  return (
    <Link to={`/vitals/${slug}?range=${days}`} className="card vit-card">
      <span className="vit-card-head">
        <Icon name={vitalIcons[slug] ?? 'activity'} />
        <span>{t(`types.${slug}`)}</span>
        <Icon className="vit-card-link" name="chevron-right" />
      </span>
      {item.latest ? (
        <>
          <span className="tiny muted">{t('details.latest')}</span>
          <span className="vit-card-value num">
            {measurementValue(item.latest)} <small>{TYPE_UNIT[slug]}</small>
          </span>
          {slug === 'bp' && item.latest.values.pulse !== null && item.latest.values.pulse !== undefined && (
            <span className="small muted">
              {t('components.pulse')} {measurementValue({ type: 'pulse', values: { value: item.latest.values.pulse } })} /min
            </span>
          )}
          <span className="tiny muted">
            {formatDateTime(item.latest.at)} · {formatAgo(item.latest.at, t)}
          </span>
          <span className="tiny muted">{t('overview.count', { count: item.count })}</span>
          {!item.latest.verified && <span className="badge neutral">{t('details.unverified')}</span>}
        </>
      ) : (
        <span className="small muted">{t('overview.none')}</span>
      )}
      <div className="vit-card-trend">
        <div className="vit-card-trend-head"><span>{t('overview.periodMean')}</span>{average !== null && <strong className="num">{average} <small>{TYPE_UNIT[slug]}</small></strong>}</div>
        {series.isPending ? <span className="tiny muted vit-mini-empty">{t('common:state.loading')}</span> : data ? (
          <VitalMiniChart series={data} slug={slug} from={from} to={to} />
        ) : <span className="tiny muted vit-mini-empty">{t('overview.noSeries')}</span>}
        {stats && (slug === 'bp' ? (
          <div className="vit-mini-legend tiny muted"><span><i className="vit-mini-sys" />{t('components.sysShort')}</span><span><i className="vit-mini-dia" />{t('components.diaShort')}</span></div>
        ) : (
          <span className="tiny muted">{t('overview.span', { from: formatValue(stats.min, slug), to: formatValue(stats.max, slug), unit: TYPE_UNIT[slug] })}</span>
        ))}
        {stats && <div className="vit-card-period-facts tiny muted"><span>{t('analytics.daysShort', { count: measuredDays(points).size })}</span><span>{t('analytics.periodCount', { count: stats.count })}</span></div>}
      </div>
    </Link>
  )
}

export default function VitalsPage() {
  const { t } = useTranslation('vitals')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const [sheet, setSheet] = useState<VitalSlug | null>(null)
  const [days, setDays] = useState<number>(30)
  const overview = useQuery({ queryKey: vitalsKeys.overview(personId ?? ''), queryFn: () => getOverview(personId!), enabled: personId !== null })
  const items = Array.isArray(overview.data) ? overview.data : []
  const withData = items.filter((i) => i.latest)
  const without = items.filter((i) => !i.latest)
  const codeOf: Record<string, string> = { bp: 'bp_systolic' }
  useTheaContext({
    module: 'vitals',
    screen: 'overview',
    personId,
    entities: withData.map((i) => ({ type: 'observation_code', id: codeOf[i.type] ?? i.code, label: t(`types.${i.type}`) })),
    range: { from: rangeStart(days), to: todayIso() },
    viewText: t('nav.title'),
  })
  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const Sheet = sheet ? SHEETS[sheet] : null
  const canWrite = person.canWrite ?? false
  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <Button icon="note" onClick={openContext}>{t('details.personNotes')}</Button>
          <Link className="btn" to="/trends">
            <Icon name="activity" />
            {t('nav.trends')}
          </Link>
          <Link className="btn" to="/vitals/import">
            <Icon name="upload" />
            {t('nav.import')}
          </Link>
        </>
      }
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      {canWrite && (
        <section className="vit-overview-quick" aria-label={t('overview.quickTitle')}>
          <div className="vit-overview-quick-label"><Icon name="plus" /> <strong>{t('overview.quickTitle')}</strong></div>
          <div className="vit-overview-quick-actions">
            {QUICK.map((slug) => (
              <Button key={slug} icon={vitalIcons[slug]} onClick={() => setSheet(slug)}>{t(`types.${slug}`)}</Button>
            ))}
          </div>
        </section>
      )}
      {overview.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : overview.error ? (
        <EmptyState compact error icon="info" title={vitalsError(overview.error, t)} action={<Button icon="refresh" onClick={() => void overview.refetch()}>{t('journal.retry')}</Button>} />
      ) : (
        <section className="vit-overview-analytics" aria-label={t('overview.trends')}>
          {withData.length === 0 && <EmptyState compact icon="heart" title={t('overview.emptyTitle')} text={t('overview.emptyText')} />}
          <div className="vit-overview-head">
            <div className="stack">
              <h2>{t('overview.trends')}</h2>
              <p className="small muted">{formatDate(rangeStart(days))} – {formatDate(todayIso())} · {t('overview.trendHint')}</p>
            </div>
            <div className="seg" role="group" aria-label={t('chart.range')}>
              {VITAL_RANGES.map((period) => <button key={period} type="button" aria-pressed={days === period} onClick={() => setDays(period)}>{t(`chart.ranges.${period}`)}</button>)}
            </div>
          </div>
          {VITAL_GROUPS.map((group) => {
            const cards = group.types.flatMap((slug) => withData.filter((item) => item.type === slug))
            const emptyTypes = group.types.flatMap((slug) => without.filter((item) => item.type === slug))
            if (cards.length === 0 && emptyTypes.length === 0 && group.id !== 'heart') return null
            return (
              <section key={group.id} className="vit-overview-group" aria-labelledby={`vit-overview-${group.id}`}>
                <h3 id={`vit-overview-${group.id}`} className="vit-overview-group-title"><Icon name={group.icon} /> {t(`nav.groups.${group.id}`)}</h3>
                <div className="vit-cards">
                  {cards.map((item) => <TypeCard key={item.type} item={item} personId={person.id} days={days} />)}
                  {group.id === 'heart' && (
                    <Link to="/ecg" className="card vit-card vit-ecg-card">
                      <span className="vit-card-head"><Icon name="activity" /><span>{t('nav.ecg')}</span><Icon className="vit-card-link" name="chevron-right" /></span>
                      <span className="vit-card-feature" aria-hidden="true"><svg viewBox="0 0 180 52" fill="none"><path d="M0 29h32q7 0 12-6t12 6h13l5 8 8-29 10 39 8-18h14q9-13 18 0h48" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"/></svg></span>
                      <span className="tiny muted">{t('overview.ecgSketch')}</span>
                      <span className="small muted">{t('overview.ecgHint')}</span>
                      <span className="vit-card-action">{t('overview.ecgOpen')} <Icon name="chevron-right" /></span>
                    </Link>
                  )}
                </div>
                {emptyTypes.length > 0 && (
                  <div className="vit-without"><span className="small muted">{t('overview.without')}</span>{emptyTypes.map((item) => (
                    <Link key={item.type} to={`/vitals/${item.type}`} className="btn small ghost">{t(`types.${item.type}`)} <Icon name="chevron-right" /></Link>
                  ))}</div>
                )}
              </section>
            )
          })}
        </section>
      )}
      <ContextPanel initiallyOpen={false} tabs={[{ id: 'notes', content: <div className="stack"><h3>{t('details.personNotesTitle', { person: person.displayName })}</h3><p className="small muted">{t('details.personNotesHint')}</p><NotesPanel key={person.id} targetType="person" targetId={person.id} canWrite={canWrite} /></div> }]} />
      {Sheet && <Sheet personId={person.id} onClose={() => setSheet(null)} />}
    </Page>
  )
}
