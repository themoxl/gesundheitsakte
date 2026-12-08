/**
 * "Notfall auf einen Blick" (read-only): blood group and contacts from the person row, active allergies and the
 * emergency data (organ donation, implants …) from the summary contract (GET /api/v1/summary/{id}?purpose=emergency).
 * Nothing is re-implemented here; editing happens in the Notfallübersicht and the record modules.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage, type Schemas } from '@/core/api'
import { EmptyState, LoadingLine } from '@/core/ui'
import { fetchEmergencySummary, i18nKey, profileKeys, type SummaryItem } from './api'
import { PhoneLink } from './parts'

type Person = Schemas['PersonRead']

/** Sections of other modules shown here (in this order); everything else stays in the Notfallübersicht. */
export const GLANCE_SECTIONS = ['allergies', 'emergency_profile'] as const

function ItemLine({ item }: { item: SummaryItem }) {
  const { t } = useTranslation('profile')
  const key = i18nKey(item.labelKey)
  const label = key ? t(key, { defaultValue: item.label }) : item.label
  return (
    <li className={item.tone === 'beachten' ? 'prf-glance-item is-beachten' : 'prf-glance-item'}>
      <span className="prf-glance-label">{label}</span>
      <span className="prf-glance-value">
        {item.value || '–'}
        {item.detail && <span className="muted small"> · {item.detail}</span>}
      </span>
    </li>
  )
}

export function EmergencyGlance({ person }: { person: Person }) {
  const { t } = useTranslation('profile')
  // other modules do not invalidate the summary when they change: refetch whenever the page mounts
  const summary = useQuery({
    queryKey: profileKeys.summary(person.id),
    queryFn: () => fetchEmergencySummary(person.id),
    staleTime: 0,
  })
  const contacts = person.emergencyContacts ?? []
  const sections = GLANCE_SECTIONS.map((key) => summary.data?.sections.find((s) => s.key === key)).filter(
    (s): s is NonNullable<typeof s> => s !== undefined,
  )
  return (
    <div className="stack prf-glance">
      <ul className="prf-glance-list">
        <li className="prf-glance-item">
          <span className="prf-glance-label">{t('fields.bloodGroup')}</span>
          <span className="prf-glance-value">{person.bloodGroup ?? <span className="muted">{t('glance.unknown')}</span>}</span>
        </li>
        <li className="prf-glance-item">
          <span className="prf-glance-label">{t('basics.contacts')}</span>
          <span className="prf-glance-value">
            {contacts.length === 0 ? (
              <span className="muted">{t('basics.noContacts')}</span>
            ) : (
              contacts.map((c, index) => (
                <span key={`${c.name}-${index}`} className="prf-glance-contact">
                  {c.name}
                  {c.phone && (
                    <>
                      {' '}
                      <PhoneLink phone={c.phone} />
                    </>
                  )}
                </span>
              ))
            )}
          </span>
        </li>
      </ul>
      {summary.isPending ? (
        <LoadingLine label={t('loading')} />
      ) : summary.isError ? (
        <EmptyState compact error icon="alert" title={t('glance.loadError')} text={errorMessage(summary.error, t, 'profile')} />
      ) : (
        sections.map((section) => {
          const key = i18nKey(section.titleKey)
          const title = key ? t(key, { defaultValue: section.title || section.key }) : section.title || section.key
          return (
            <section key={section.key} className="prf-glance-section" aria-label={title}>
              <h4>{title}</h4>
              {section.items.length === 0 ? (
                <p className="muted small">{section.emptyText ?? t('glance.empty')}</p>
              ) : (
                <ul className="prf-glance-list">
                  {section.items.map((item, index) => (
                    <ItemLine key={`${item.sourceRef?.id ?? ''}-${index}`} item={item} />
                  ))}
                </ul>
              )}
            </section>
          )
        })
      )}
      <p className="small">
        <Link to="/emergency">{t('glance.open')}</Link> <span className="muted">· {t('glance.hint')}</span>
      </p>
    </div>
  )
}
