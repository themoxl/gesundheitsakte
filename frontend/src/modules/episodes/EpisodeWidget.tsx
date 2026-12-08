/** Dashboard widget: facts of the running episode of the active person (no values in family view). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatNumber } from '@/core/format'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { episodeKeys, getActiveEpisode, getEpisodeDetail } from './api'
import { LastAdministration } from './LastAdministration'
import { formatDuration, useNow } from './time'

export function EpisodeWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('episodes')
  const now = useNow()
  const active = useQuery({
    queryKey: episodeKeys.active(personId ?? ''),
    queryFn: () => getActiveEpisode(personId!),
    enabled: personId !== null,
  })
  const episode = active.data ?? null
  const detail = useQuery({
    queryKey: episodeKeys.detail(episode?.id ?? ''),
    queryFn: () => getEpisodeDetail(episode!.id),
    enabled: episode !== null,
  })
  if (!personId) return <p className="muted small">{t('noPerson')}</p>
  if (!episode) return <p className="muted small">{t('widget.none')}</p>
  return (
    <div className="stack epi-widget">
      <p className="small">
        <Link to={`/episodes/${episode.id}`}>
          <strong>{episode.title}</strong>
        </Link>{' '}
        · {t('detail.running', { duration: formatDuration(now - new Date(episode.startedAt).getTime(), t) })}
      </p>
      <p className="small muted">
        {t('widget.readings', { count: episode.stats.readingCount })}
        {episode.stats.maxTemperature !== null && ` · ${t('widget.max', { value: formatNumber(episode.stats.maxTemperature, 1) })}`}
      </p>
      <LastAdministration last={detail.data?.lastAdministration} className="small" />
    </div>
  )
}
