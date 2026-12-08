/** Vitals overview: one card per type with the latest measurement (value, time, count). No judgement. */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, LoadingLine, PersonBadge } from '@/core/ui'
import { getOverview, vitalsError, vitalsKeys, type TypeOverview, type VitalSlug } from './api'
import { formatAgo, measurementValue, TYPE_UNIT } from './format'
import { SHEETS } from './QuickSheets'
import { vitalIcons } from './TypeNav'
import './vitals.css'

const QUICK: VitalSlug[] = ['bp', 'weight', 'temperature', 'spo2', 'pulse']

function TypeCard({ item }: { item: TypeOverview }) {
  const { t } = useTranslation('vitals')
  const slug = item.type as VitalSlug
  return (
    <Link to={`/vitals/${slug}`} className="card vit-card">
      <span className="vit-card-head">
        <Icon name={vitalIcons[slug] ?? 'activity'} />
        <span>{t(`types.${slug}`)}</span>
      </span>
      {item.latest ? (
        <>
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
        </>
      ) : (
        <span className="small muted">{t('overview.none')}</span>
      )}
    </Link>
  )
}

export default function VitalsPage() {
  const { t } = useTranslation('vitals')
  const { person } = useActivePerson()
  const personId = person?.id ?? null
  const [sheet, setSheet] = useState<VitalSlug | null>(null)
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
          <Link className="btn" to="/vitals/import">
            <Icon name="upload" />
            {t('nav.import')}
          </Link>
        </>
      }
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      {overview.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : overview.error ? (
        <EmptyState compact error icon="info" title={vitalsError(overview.error, t)} />
      ) : withData.length === 0 ? (
        <EmptyState
          icon="heart"
          title={t('overview.emptyTitle')}
          text={t('overview.emptyText')}
          action={
            canWrite ? (
              <Button variant="primary" onClick={() => setSheet('bp')}>
                {t('overview.emptyAction')}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="vit-cards">
          {withData.map((item) => (
            <TypeCard key={item.type} item={item} />
          ))}
        </div>
      )}
      {without.length > 0 && withData.length > 0 && (
        <p className="small muted vit-without">
          {t('overview.without')}{' '}
          {without.map((item, index) => (
            <span key={item.type}>
              {index > 0 && ' · '}
              <Link to={`/vitals/${item.type}`}>{t(`types.${item.type}`)}</Link>
            </span>
          ))}
        </p>
      )}
      <ContextPanel
        tabs={[
          {
            id: 'details',
            label: t('overview.captureTab'),
            content: (
              <div className="stack">
                {canWrite ? (
                  <div className="vit-quick-list">
                    {QUICK.map((slug) => (
                      <Button key={slug} icon={vitalIcons[slug]} onClick={() => setSheet(slug)}>
                        {t(`types.${slug}`)}
                      </Button>
                    ))}
                  </div>
                ) : (
                  <p className="muted small">{t('overview.readOnly')}</p>
                )}
                <p className="tiny muted">{t('overview.hint')}</p>
                <Link to="/vitals/integrations" className="text-btn">
                  {t('nav.integrations')}
                </Link>
              </div>
            ),
          },
        ]}
      />
      {Sheet && <Sheet personId={person.id} onClose={() => setSheet(null)} />}
    </Page>
  )
}
