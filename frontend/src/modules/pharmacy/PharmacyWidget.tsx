/**
 * Start page widget: expiry counts of the Hausapotheke (person + household, or household only in the family
 * view) and the packages that are expired or expire soon. Text with every state, never colour only.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { Badge } from '@/core/ui'
import { getOverview, listItems, pharmacyKeys } from './api'
import { expiryText, StateBadge } from './shared'
import './pharmacy.css'

const MAX_ROWS = 5

export function PharmacyWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('pharmacy')
  const overview = useQuery({ queryKey: pharmacyKeys.overview(personId), queryFn: () => getOverview(personId) })
  const attention = useQuery({
    queryKey: pharmacyKeys.attention(personId),
    queryFn: () =>
      listItems({ personId, scope: personId ? 'person' : 'household', statuses: ['in_stock'], states: ['expired', 'soon'] }),
  })

  if (overview.isPending) return <p className="muted small">{t('common:state.loading')}</p>
  const counts = overview.data?.counts
  const rows = [...(attention.data?.items ?? [])]
    .sort((a, b) => (a.effectiveExpiry ?? '').localeCompare(b.effectiveExpiry ?? ''))
    .slice(0, MAX_ROWS)

  return (
    <div className="stack pha-widget">
      {!personId && <p className="tiny muted">{t('widget.householdOnly')}</p>}
      {counts && (
        <div className="row wrap">
          <Link to="/pharmacy?state=expired" className="pha-widget-count">
            <Badge tone={counts.expired ? 'danger' : 'neutral'}>{t('widget.expired', { count: counts.expired })}</Badge>
          </Link>
          <Link to="/pharmacy?state=soon" className="pha-widget-count">
            <Badge tone={counts.soon ? 'warn' : 'neutral'}>{t('widget.soon', { count: counts.soon })}</Badge>
          </Link>
          {counts.unknown > 0 && (
            <Link to="/pharmacy?state=unknown" className="pha-widget-count">
              <Badge tone="neutral">{t('widget.unknown', { count: counts.unknown })}</Badge>
            </Link>
          )}
        </div>
      )}
      {rows.length === 0 ? (
        <p className="small muted">{t('widget.none')}</p>
      ) : (
        <ul className="list-plain">
          {rows.map((item) => (
            <li key={item.id} className="pha-widget-row">
              <Link to={`/pharmacy?item=${item.id}`}>{item.name}</Link>
              <span className="small muted num">{expiryText(item)}</span>
              <StateBadge state={item.expiryState} />
            </li>
          ))}
        </ul>
      )}
      <Link to="/pharmacy" className="small">
        {t('widget.open')}
      </Link>
    </div>
  )
}
