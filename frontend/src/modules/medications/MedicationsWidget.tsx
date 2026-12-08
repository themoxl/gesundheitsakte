/** Dashboard widget: active medications of the person and "Rezept holen bis" dates (Reichweite arithmetic). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate } from '@/core/format'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { listMedications, medicationKeys } from './api'
import { scheduleText } from './parts'

export function MedicationsWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('medications')
  const medications = useQuery({
    queryKey: medicationKeys.list(personId ?? '', 'all'),
    queryFn: () => listMedications(personId!, null),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('noPerson')}</p>
  const active = (medications.data?.items ?? []).filter((m) => m.status === 'active')
  const soon = new Date(Date.now() + 14 * 86_400_000).toISOString().slice(0, 10)
  const reorders = active.filter((m) => m.reach?.status === 'ok' && m.reach.reorderBy && m.reach.reorderBy <= soon)
  return (
    <div className="stack med-widget">
      <p className="small">
        <Link to="/medications">{t('widget.count', { count: active.length })}</Link>
      </p>
      <ul className="small">
        {active.slice(0, 6).map((m) => (
          <li key={m.id}>
            <strong>{m.name}</strong>{' '}
            <span className="mono muted">{m.schedule ? scheduleText(m.schedule, t) : m.asNeeded ? t('reach.as_needed') : ''}</span>
          </li>
        ))}
      </ul>
      {reorders.map((m) => (
        <p key={m.id} className="note-strip warning small">
          {t('widget.reorder', { date: formatDate(m.reach?.reorderBy), name: m.name })}
        </p>
      ))}
    </div>
  )
}
