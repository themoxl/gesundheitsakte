/**
 * Notfallübersicht: sections of all modules (summary contract) in the middle, own emergency fields as an edit
 * form in the right sidebar (Details · Notizen), opt-in offline copy per person on this device.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatDateTime } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { EmptyState, Icon, LoadingLine, PersonBadge } from '@/core/ui'
import { emergencyKeys, getProfile } from './api'
import { OfflineBanner } from './OfflineBanner'
import { OfflineEmergency } from './OfflineEmergency'
import { OfflinePanel } from './OfflinePanel'
import { ProfileForm } from './ProfileForm'
import { SummarySections } from './SummarySections'
import { useEmergencySummary } from './useEmergencySummary'
import './emergency.css'

/** Online page, or the offline copies of this device when the shell reports the server as unreachable. */
export default function EmergencyPage() {
  const { offline } = useAuth()
  return offline ? <OfflineEmergency /> : <OnlineEmergencyPage />
}

function OnlineEmergencyPage() {
  const { t } = useTranslation('emergency')
  const { person } = useActivePerson()
  const personId = person?.id ?? null

  const summary = useEmergencySummary(personId)
  const profile = useQuery({
    queryKey: emergencyKeys.profile(personId ?? ''),
    queryFn: () => getProfile(personId!),
    enabled: personId !== null,
  })
  const profileId = profile.data?.id ?? null

  useTheaContext({
    module: 'emergency',
    screen: 'overview',
    personId,
    entities: profileId ? [{ type: 'emergency_profile', id: profileId, label: t('nav.title') }] : [],
    viewText: t('nav.title'),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  const offlineSavedAt = summary.data?.offlineSavedAt ?? null
  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <Link className="btn" to="/emergency/print">
            <Icon name="document" />
            {t('print.open')}
          </Link>
        </>
      }
    >
      <div className="emg-layout">
        {offlineSavedAt && <OfflineBanner savedAt={offlineSavedAt} />}
        {summary.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : summary.error ? (
          <EmptyState error icon="alert" title={t('loadError')} text={errorMessage(summary.error, t)} />
        ) : summary.data ? (
          <>
            <p className="muted small emg-generated">
              {t('generatedAt', { date: formatDateTime(summary.data.summary.generatedAt) })}
            </p>
            <SummarySections sections={summary.data.summary.sections} />
          </>
        ) : null}
        <OfflinePanel
          personId={person.id}
          summary={offlineSavedAt ? null : (summary.data?.summary ?? null)}
          dataUpdatedAt={offlineSavedAt ? 0 : summary.dataUpdatedAt}
        />
      </div>
      <ContextPanel
        tabs={[
          {
            id: 'details',
            content: profile.isPending ? (
              <LoadingLine label={t('common:state.loading')} />
            ) : profile.error && !offlineSavedAt ? (
              <EmptyState compact error icon="alert" title={t('loadError')} text={errorMessage(profile.error, t)} />
            ) : (
              <ProfileForm
                personId={person.id}
                personName={person.displayName}
                personColor={person.color}
                profile={profile.data}
                canWrite={(person.canWrite ?? false) && !offlineSavedAt && profile.data !== undefined}
              />
            ),
          },
          {
            id: 'notes',
            content: profileId ? (
              <NotesPanel key={profileId} targetType="emergency_profile" targetId={profileId} canWrite={(person.canWrite ?? false) && !offlineSavedAt} />
            ) : (
              <p className="muted small">{t('notesAfterSave')}</p>
            ),
          },
        ]}
      />
    </Page>
  )
}
