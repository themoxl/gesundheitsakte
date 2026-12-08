/** Vitalwerte navigation with the active person's measurement counts. */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Icon, type IconName } from '@/core/ui'
import { getOverview, VITAL_SLUGS, vitalsKeys, type VitalSlug } from './api'

export const vitalIcons: Record<VitalSlug, IconName> = {
  bp: 'heart',
  pulse: 'activity',
  resting_pulse: 'activity',
  temperature: 'thermometer',
  weight: 'user',
  spo2: 'activity',
  respiratory_rate: 'activity',
  height: 'user',
  bmi: 'user',
}

export function TypeNav({ onNavigate }: { onNavigate: () => void }) {
  const { t } = useTranslation('vitals')
  const { personId } = useActivePerson()
  const overview = useQuery({
    queryKey: vitalsKeys.overview(personId ?? ''),
    queryFn: () => getOverview(personId!),
    enabled: personId !== null,
  })
  const counts = new Map((Array.isArray(overview.data) ? overview.data : []).map((o) => [o.type, o.count]))
  const items: { to: string; label: string; icon: IconName; count?: number }[] = [
    { to: '/vitals', label: t('nav.overview'), icon: 'activity' },
    ...VITAL_SLUGS.map((slug) => ({
      to: `/vitals/${slug}`,
      label: t(`types.${slug}`),
      icon: vitalIcons[slug],
      count: counts.get(slug),
    })),
    { to: '/vitals/import', label: t('nav.import'), icon: 'upload' },
    { to: '/vitals/integrations', label: t('nav.integrations'), icon: 'link' },
  ]
  return (
    <nav className="nav" aria-label={t('nav.types')}>
      <div className="nav-section">{t('nav.title')}</div>
      {items.map(({ to, label, icon, count }) => (
        <NavLink key={to} to={to} end className="nav-item" title={label} aria-label={label} onClick={onNavigate}>
          <Icon name={icon} />
          <span className="nav-label">{label}</span>
          {count ? <span className="nav-count">{count}</span> : null}
        </NavLink>
      ))}
    </nav>
  )
}
