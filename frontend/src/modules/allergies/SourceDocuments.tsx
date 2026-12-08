/** "Quelle" tab: documents linked as source (core links) + picker to link another document of the person. */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate } from '@/core/format'
import { Button, Icon, IconButton, Select } from '@/core/ui'
import { allergyKeys, listDocuments } from './api'

export interface SourceDocumentsProps {
  personId: string
  linked: Array<{ id: string; label: string }>
  canWrite: boolean
  busy?: boolean
  onLink: (documentId: string) => void
  onUnlink: (documentId: string) => void
}

export function SourceDocuments({ personId, linked, canWrite, busy, onLink, onUnlink }: SourceDocumentsProps) {
  const { t } = useTranslation('allergies')
  const [choice, setChoice] = useState('')
  const documents = useQuery({
    queryKey: allergyKeys.documents(personId),
    queryFn: () => listDocuments(personId),
    enabled: canWrite,
  })
  const linkedIds = new Set(linked.map((d) => d.id))
  const options = (documents.data?.items ?? [])
    .filter((d) => !linkedIds.has(d.id))
    .map((d) => ({
      value: d.id,
      label: [d.title || d.originalFilename, d.documentDate ? formatDate(d.documentDate) : null].filter(Boolean).join(' · '),
    }))

  return (
    <div className="stack alg-sources">
      <h3>{t('source.title')}</h3>
      {linked.length === 0 ? (
        <p className="muted small">{t('source.empty')}</p>
      ) : (
        <ul className="alg-source-list">
          {linked.map((doc) => (
            <li key={doc.id} className="row">
              <Icon name="document" />
              <Link to={`/documents/${doc.id}`} className="alg-source-link">
                {doc.label || doc.id}
              </Link>
              {canWrite && (
                <IconButton icon="x" label={t('source.unlink')} disabled={busy} onClick={() => onUnlink(doc.id)} />
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite &&
        (documents.isSuccess && (documents.data.items.length ?? 0) === 0 ? (
          <p className="muted small">{t('source.noDocuments')}</p>
        ) : (
          <div className="row alg-source-pick">
            <Select
              aria-label={t('source.choose')}
              value={choice}
              onChange={(e) => setChoice(e.target.value)}
              placeholder={t('source.choose')}
              options={options}
            />
            <Button
              size="small"
              icon="link"
              disabled={!choice}
              busy={busy}
              onClick={() => {
                onLink(choice)
                setChoice('')
              }}
            >
              {t('source.link')}
            </Button>
          </div>
        ))}
    </div>
  )
}
