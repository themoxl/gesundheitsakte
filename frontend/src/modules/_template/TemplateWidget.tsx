import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { listEntries, templateKeys } from './api'

/** Dashboard widget: rendered inside a `.panel` on the start page. */
export function TemplateWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('template')
  const entries = useQuery({
    queryKey: templateKeys.list(personId ?? ''),
    queryFn: () => listEntries(personId!),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('noPerson')}</p>
  return <p className="small">{t('widget.count', { count: entries.data?.total ?? 0 })}</p>
}
