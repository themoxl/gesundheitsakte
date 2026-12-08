/**
 * Generic renderer for summary sections of ALL modules (GET /api/v1/summary/{person_id}?purpose=emergency).
 * Modules contribute sections via their backend SummaryProvider; this component knows none of them.
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate } from '@/core/format'
import { cx } from '@/core/ui'
import type { SummaryItem, SummarySection } from './api'

/** `ns:key` stays; dotted `ns.key` (persons core) becomes `ns:key`. */
export function i18nKey(key: string | null | undefined): string | null {
  if (!key) return null
  if (key.includes(':')) return key
  const dot = key.indexOf('.')
  return dot > 0 ? `${key.slice(0, dot)}:${key.slice(dot + 1)}` : key
}

/** Frontend routes of entity types known to the record modules; unknown types get no link. */
/** Fallback when the server sent no `url` (it normally resolves every item via the entity registry). */
const ENTITY_ROUTES: Record<string, (id: string) => string> = {
  person: () => "/persons",
  document: (id) => `/documents/${id}`,
  condition: (id) => `/conditions/${id}`,
  allergy: (id) => `/allergies/${id}`,
  procedure: (id) => `/procedures/${id}`,
  immunization: (id) => `/immunizations/${id}`,
  emergency_profile: () => '/emergency',
  medication: (id) => `/medications?medication=${id}`,
  pharmacy_item: (id) => `/pharmacy?item=${id}`,
  checkup_entry: (id) => `/checkups?entry=${id}`,
  imaging_study: (id) => `/imaging/studies/${id}`,
  episode: (id) => `/episodes/${id}`,
  lab_report: (id) => `/labs?report=${id}`,
}

export function entityUrl(ref: SummaryItem['sourceRef'], url?: string | null): string | null {
  if (url && url.startsWith('/')) return url
  if (!ref) return null
  const route = ENTITY_ROUTES[ref.type]
  return route ? route(encodeURIComponent(ref.id)) : null
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function displayValue(value: string): string {
  return ISO_DATE.test(value) ? formatDate(value) : value
}

function ItemRow({ item, links }: { item: SummaryItem; links: boolean }) {
  const { t } = useTranslation('emergency')
  const labelKey = i18nKey(item.labelKey)
  const label = labelKey ? t(labelKey, { defaultValue: item.label }) : item.label
  const url = links ? entityUrl(item.sourceRef, item.url) : null
  const emphasis = item.tone === 'beachten'
  return (
    <li className={cx('emg-item', emphasis && 'is-beachten')}>
      <span className="emg-item-label">
        {url && item.sourceRef?.type !== 'emergency_profile' ? <Link to={url}>{label}</Link> : label}
        {emphasis && <span className="sr-only"> ({t('summary.emphasis')})</span>}
      </span>
      <span className="emg-item-value">{item.value ? displayValue(item.value) : '–'}</span>
      {item.detail && <span className="emg-item-detail">{item.detail}</span>}
    </li>
  )
}

export function SummarySections({ sections, links = true }: { sections: SummarySection[]; links?: boolean }) {
  const { t } = useTranslation('emergency')
  return (
    <div className="emg-sections">
      {sections.map((section) => {
        const titleKey = i18nKey(section.titleKey)
        const title = titleKey ? t(titleKey, { defaultValue: section.title || section.key }) : section.title || section.key
        return (
          <section key={section.key} className="emg-section" data-module={section.module} aria-label={title}>
            <h2 className="emg-section-title">{title}</h2>
            {section.items.length === 0 ? (
              <p className="emg-empty">{section.emptyText ?? t('summary.emptySection')}</p>
            ) : (
              <ul className="emg-items">
                {section.items.map((item, index) => (
                  <ItemRow key={`${item.sourceRef?.id ?? ''}-${index}`} item={item} links={links} />
                ))}
              </ul>
            )}
          </section>
        )
      })}
    </div>
  )
}
