/** Dashboard widget: latest vital signs of the active person (value + time, no judgement). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate } from '@/core/format'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { getOverview, vitalsKeys, type VitalSlug } from './api'
import { measurementText } from './format'
import './vitals.css'

const SHOWN: VitalSlug[] = ['bp', 'pulse', 'weight', 'temperature', 'spo2']

export function VitalsWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('vitals')
  const overview = useQuery({ queryKey: vitalsKeys.overview(personId ?? ''), queryFn: () => getOverview(personId!), enabled: personId !== null })
  if (!personId) return <p className="muted small">{t('widget.family')}</p>
  const items = (Array.isArray(overview.data) ? overview.data : []).filter((o) => SHOWN.includes(o.type as VitalSlug) && o.latest)
  if (overview.isPending) return <p className="muted small">{t('common:state.loading')}</p>
  return (
    <div className="vit-widget">
      {items.length === 0 ? (
        <p className="muted small">{t('widget.empty')}</p>
      ) : (
        <ul className="list-plain">
          {items.map((item) => (
            <li key={item.type}>
              <Link className="grow" to={`/vitals/${item.type}`}>
                {t(`types.${item.type}`)}
              </Link>
              <span className="num">{item.latest ? measurementText(item.latest, t) : ''}</span>
              <span className="tiny muted">{item.latest ? formatDate(item.latest.at) : ''}</span>
            </li>
          ))}
        </ul>
      )}
      <Link to="/vitals" className="text-btn small">
        {t('widget.all')}
      </Link>
    </div>
  )
}
