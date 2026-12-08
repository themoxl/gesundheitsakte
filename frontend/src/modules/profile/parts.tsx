/** Small building blocks of the profile page: expiry badge, links, document thumbnails and the document picker. */
import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { Badge, Field, Icon, Select } from '@/core/ui'
import { listDocuments, profileKeys, safeWebsite, telHref, type DocumentRef, type Insurance } from './api'

export function ExpiryBadge({ insurance }: { insurance: Pick<Insurance, 'expiryStatus' | 'daysUntilExpiry'> }) {
  const { t } = useTranslation('profile')
  if (insurance.expiryStatus === 'expired') return <Badge tone="danger">{t('insurance.expired')}</Badge>
  if (insurance.expiryStatus === 'expiring') {
    const days = insurance.daysUntilExpiry ?? 0
    return <Badge tone="warn">{days <= 0 ? t('insurance.expiringToday') : t('insurance.expiringIn', { count: days })}</Badge>
  }
  return null
}

export function PhoneLink({ phone }: { phone: string | null | undefined }) {
  if (!phone) return null
  const href = telHref(phone)
  return href ? <a href={href}>{phone}</a> : <span>{phone}</span>
}

export function WebsiteLink({ website }: { website: string | null | undefined }) {
  if (!website) return null
  const href = safeWebsite(website)
  return href ? (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {website}
    </a>
  ) : (
    <span>{website}</span>
  )
}

/** Thumbnail of a linked document (page 1 via the documents core); falls back to a document icon. */
export function DocThumb({ doc, caption, large = false }: { doc: DocumentRef; caption?: ReactNode; large?: boolean }) {
  const { t } = useTranslation('profile')
  const [failed, setFailed] = useState(false)
  return (
    <a className={large ? 'prf-thumb large' : 'prf-thumb'} href={doc.fileUrl} target="_blank" rel="noreferrer" title={t('documents.open')}>
      {failed ? (
        <span className="prf-thumb-fallback" aria-hidden="true">
          <Icon name="document" />
        </span>
      ) : (
        <img src={doc.thumbUrl} alt={doc.label} loading="lazy" onError={() => setFailed(true)} />
      )}
      <span className="prf-thumb-caption">{caption ?? doc.label}</span>
    </a>
  )
}

export interface DocumentPickerProps {
  personId: string
  label: string
  value: string | null
  onChange: (documentId: string | null) => void
  /** Currently linked document (shown even if the list is still loading) */
  current?: DocumentRef | null
}

/** Select one of the person's documents (card photo, scan). Upload happens on the documents page. */
export function DocumentPicker({ personId, label, value, onChange, current }: DocumentPickerProps) {
  const { t } = useTranslation('profile')
  const documents = useQuery({ queryKey: profileKeys.documents(personId), queryFn: () => listDocuments(personId), staleTime: 60_000 })
  const items = documents.data?.items ?? []
  const options = items.map((d) => ({
    value: d.id,
    label: [d.title || d.originalFilename, d.documentDate ? formatDate(d.documentDate) : null].filter(Boolean).join(' · '),
  }))
  if (current && !items.some((d) => d.id === current.id)) options.unshift({ value: current.id, label: current.label })
  const selected = items.find((d) => d.id === value)
  const preview: DocumentRef | null =
    current && current.id === value
      ? current
      : selected
        ? {
            id: selected.id,
            label: selected.title || selected.originalFilename,
            mime: selected.mime,
            fileUrl: selected.fileUrl || `/api/v1/documents/${selected.id}/file`,
            thumbUrl: `/api/v1/documents/${selected.id}/pages/1/thumb?width=320`,
          }
        : null
  return (
    <div className="prf-picker">
      <Field label={label} hint={documents.isSuccess && items.length === 0 && !current ? t('documents.noDocuments') : undefined}>
        <Select value={value ?? ''} placeholder={t('documents.none')} options={options} onChange={(e) => onChange(e.target.value || null)} />
      </Field>
      {preview && <DocThumb doc={preview} />}
    </div>
  )
}
