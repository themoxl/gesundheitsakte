/** Dashboard widget: primary insurance (with card validity) and the family doctor of the active person. */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { listCareTeam, listInsurances, profileKeys } from './api'
import { ExpiryBadge, PhoneLink } from './parts'

export function ProfileWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('profile')
  const insurances = useQuery({
    queryKey: profileKeys.insurances(personId ?? ''),
    queryFn: () => listInsurances(personId!),
    enabled: personId !== null,
  })
  const care = useQuery({ queryKey: profileKeys.care(personId ?? ''), queryFn: () => listCareTeam(personId!), enabled: personId !== null })
  if (!personId) return <p className="muted small">{t('widget.noPerson')}</p>
  const primary = insurances.data?.items.find((i) => i.isPrimary) ?? null
  const team = care.data?.items ?? []
  const doctor = team.find((c) => c.role === 'hausarzt') ?? team.find((c) => c.role === 'kinderarzt') ?? null
  return (
    <div className="stack prf-widget">
      <p className="small">
        <span className="muted">{t('summary.insurance')}: </span>
        {primary ? (
          <>
            <strong>{primary.company}</strong> <ExpiryBadge insurance={primary} />
          </>
        ) : (
          <span className="muted">{t('widget.noInsurance')}</span>
        )}
      </p>
      <p className="small">
        <span className="muted">{doctor ? t(`role.${doctor.role}`) : t('role.hausarzt')}: </span>
        {doctor ? (
          <>
            <strong>{doctor.provider.name}</strong>
            {doctor.provider.phone && (
              <>
                {' · '}
                <PhoneLink phone={doctor.provider.phone} />
              </>
            )}
          </>
        ) : (
          <span className="muted">{t('widget.noDoctor')}</span>
        )}
      </p>
      <p className="small">
        <Link to="/profile">{t('widget.open')}</Link>
      </p>
    </div>
  )
}
