/** Dashboard widget "Letzte Laborwerte": values of the most recent collection date (verified only). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { Badge, LoadingLine } from '@/core/ui'
import { labKeys } from './api'
import { FlagChip } from './components/bits'
import { formatValueWithUnit } from './units'

export function LatestLabsWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('labs')
  const latest = useQuery({
    queryKey: labKeys.latest(personId ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/labs/latest', { params: { query: { person_id: personId!, limit: 8 } } })),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('widget.family')}</p>
  if (latest.isPending) return <LoadingLine label={t('common:state.loading')} />
  const data = latest.data
  if (!data || !data.date || !Array.isArray(data.values)) {
    return (
      <div className="stack">
        <p className="muted small">{t('widget.empty')}</p>
        <Link className="text-btn" to="/labs/new">
          {t('matrix.emptyAction')}
        </Link>
      </div>
    )
  }
  return (
    <div className="stack lab-widget">
      <div className="row">
        <span className="small">{t('widget.from', { date: formatDate(data.date) })}</span>
        <span className="spacer" />
        {(data.unverifiedCount ?? 0) > 0 && <Badge tone="ki">{t('unverified.count', { count: data.unverifiedCount })}</Badge>}
      </div>
      <ul className="list-plain">
        {data.values.map((v) => (
          <li key={v.observationId}>
            <Link className="grow" to={`/labs/${v.code}`}>
              {v.name}
            </Link>
            <span className={v.out ? 'num lab-out' : 'num'}>{formatValueWithUnit(v, v.decimals)}</span>
            <FlagChip flag={v.out} />
          </li>
        ))}
      </ul>
      <Link className="text-btn" to="/labs">
        {t('widget.all')}
      </Link>
    </div>
  )
}
