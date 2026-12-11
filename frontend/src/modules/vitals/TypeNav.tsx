/** Vitalwerte navigation with the active person's measurement counts. */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Icon, type IconName } from '@/core/ui'
import { getOverview, vitalsKeys, type VitalSlug } from './api'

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

/** Use the same groups in the area navigation and in the overview. ECG is a related
 * examination, not a vital measurement, and is linked from the cardiovascular group. */
export const VITAL_GROUPS: readonly { id: 'heart' | 'breathing' | 'body'; icon: IconName; types: readonly VitalSlug[] }[] = [
  { id: 'heart', icon: 'heart', types: ['bp', 'pulse', 'resting_pulse'] },
  { id: 'breathing', icon: 'activity', types: ['spo2', 'respiratory_rate'] },
  { id: 'body', icon: 'user', types: ['temperature', 'weight', 'height', 'bmi'] },
]

interface AreaItem { to: string; label: string; icon: IconName; count?: number; end?: boolean }

export function TypeNav({ onNavigate }: { onNavigate: () => void }) {
  const { t } = useTranslation('vitals')
  const { personId } = useActivePerson()
  const overview = useQuery({
    queryKey: vitalsKeys.overview(personId ?? ''),
    queryFn: () => getOverview(personId!),
    enabled: personId !== null,
  })
  const counts = new Map((Array.isArray(overview.data) ? overview.data : []).map((o) => [o.type, o.count]))
  const measurementItem = (slug: VitalSlug): AreaItem => ({
      to: `/vitals/${slug}`,
      label: t(`types.${slug}`),
      icon: vitalIcons[slug],
      count: counts.get(slug),
  })
  const sections: { id: string; label: string; items: AreaItem[] }[] = [
    { id: 'overview', label: t('nav.groups.overview'), items: [
      { to: '/vitals', label: t('nav.overview'), icon: 'activity' },
      { to: '/trends', label: t('nav.trends'), icon: 'timeline' },
    ] },
    ...VITAL_GROUPS.map((group) => ({
      id: group.id,
      label: t(`nav.groups.${group.id}`),
      items: [...group.types.map(measurementItem), ...(group.id === 'heart' ? [{ to: '/ecg', label: t('nav.ecg'), icon: 'activity' as const, end: false }] : [])],
    })),
    { id: 'sources', label: t('nav.groups.sources'), items: [
      { to: '/vitals/import', label: t('nav.import'), icon: 'upload' },
      { to: '/vitals/integrations', label: t('nav.integrations'), icon: 'link' },
    ] },
  ]
  return (
    <nav className="nav" aria-label={t('nav.types')}>
      {sections.map((section) => (
        <div key={section.id} className="nav" role="group" aria-label={section.label}>
          <div className="nav-section" aria-hidden="true">{section.label}</div>
          {section.items.map(({ to, label, icon, count, end = true }) => (
            <NavLink key={to} to={to} end={end} className="nav-item" title={label} aria-label={label} onClick={onNavigate}>
              <Icon name={icon} />
              <span className="nav-label">{label}</span>
              {count ? <span className="nav-count">{count}</span> : null}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  )
}
