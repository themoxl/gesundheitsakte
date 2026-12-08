/** Start page widget: the person's most recent imaging studies (links to the viewer). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate } from '@/core/format'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { imagingKeys, listStudies } from './api'

export function ImagingWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('imaging')
  const studies = useQuery({
    queryKey: imagingKeys.studies(personId ?? ''),
    queryFn: () => listStudies(personId!),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('widget.family')}</p>
  const items = (studies.data?.items ?? []).slice(0, 3)
  if (!studies.isPending && items.length === 0) return <p className="muted small">{t('library.empty')}</p>
  return (
    <ul className="img-widget">
      {items.map((study) => (
        <li key={study.id}>
          <Link to={`/imaging/studies/${study.id}`}>{study.label}</Link>
          <span className="muted tiny">
            {' · '}
            {[study.modalities.join(' / '), study.studyDate ? formatDate(study.studyDate) : null].filter(Boolean).join(' · ')}
          </span>
        </li>
      ))}
    </ul>
  )
}
