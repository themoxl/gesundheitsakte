import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { getOverview, immunizationKeys } from './api'

/** Start page widget: number of catalog rules that are due/open for the active person. */
export function ImmunizationsWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('immunizations')
  const overview = useQuery({
    queryKey: immunizationKeys.overview(personId ?? ''),
    queryFn: () => getOverview(personId!),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('widget.noPerson')}</p>
  if (!overview.data) return <p className="muted small">{t('common:state.loading')}</p>
  const count = overview.data.dueCount
  return (
    <div className="stack imm-widget">
      <p className="small">{count > 0 ? t('widget.due', { count }) : t('widget.none')}</p>
      <Link to="/immunizations" className="small">
        {t('widget.open')}
      </Link>
    </div>
  )
}
