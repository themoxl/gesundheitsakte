/** Right sidebar of the timeline: Details · Quelle · Notizen of the selected entry. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { BodyAssignmentSection } from '@/core/body/BodyAssignmentSection'
import { formatDate, formatDateTime } from '@/core/format'
import { NotesPanel } from '@/core/notes'
import type { Person } from '@/core/persons/PersonProvider'
import { Badge, Button, EmptyState, KeyValue, PersonBadge } from '@/core/ui'
import type { TimelineEvent } from './api'

const when = (event: TimelineEvent) => (event.precision === 'date' ? formatDate(event.at) : formatDateTime(event.at))

export function TimelineDetails({ event, person, onOpen }: { event: TimelineEvent; person: Person | null; onOpen: () => void }) {
  const { t } = useTranslation('timeline')
  return (
    <div className="stack">
      <h3>{event.title}</h3>
      <KeyValue
        items={[
          [t('fields.date'), event.end ? `${when(event)} – ${formatDate(event.end)}` : when(event)],
          [t('fields.module'), t(`modules.${event.module}`, { defaultValue: event.module })],
          [t('fields.kind'), t(`kinds.${event.kind}`, { defaultValue: event.kind })],
          [t('fields.summary'), event.summary],
          [t('fields.person'), person ? <PersonBadge name={person.displayName} color={person.color} /> : null],
        ]}
      />
      {event.tags.length > 0 && (
        <div className="row wrap">
          {event.tags.map((tag) => (
            <Badge key={tag} tone="neutral">
              {t(`kinds.${tag}`, { defaultValue: tag })}
            </Badge>
          ))}
        </div>
      )}
      {event.ref && <BodyAssignmentSection refType={event.ref.type} refId={event.ref.id} personId={event.personId} />}
      {event.url ? (
        <Button variant="primary" icon="external" onClick={onOpen}>
          {t('common:actions.open')}
        </Button>
      ) : (
        <p className="tiny muted">{t('noLink')}</p>
      )}
    </div>
  )
}

/** `document` -> page 1, `document_page` (`<doc>:<page>`) -> that page; otherwise label + link. */
export function sourcePage(event: TimelineEvent): { documentId: string; page: number } | null {
  if (!event.ref) return null
  if (event.ref.type === 'document') return { documentId: event.ref.id, page: 1 }
  if (event.ref.type === 'document_page') {
    const [documentId, raw] = event.ref.id.split(':')
    const page = Number(raw)
    if (documentId && Number.isInteger(page) && page > 0) return { documentId, page }
  }
  return null
}

export function TimelineSource({ event }: { event: TimelineEvent }) {
  const { t } = useTranslation('timeline')
  const page = sourcePage(event)
  if (page) {
    const to = `/documents/${page.documentId}${page.page > 1 ? `?page=${page.page}` : ''}`
    return (
      <div className="stack tl-source">
        <Link to={to} className="tl-source-thumb" title={t('openDocument')}>
          <img
            src={`/api/v1/documents/${page.documentId}/pages/${page.page}/thumb?width=320`}
            alt={t('sourcePage', { page: page.page, title: event.ref?.label || event.title })}
            loading="lazy"
          />
        </Link>
        <p className="tiny muted">{t('sourcePage', { page: page.page, title: event.ref?.label || event.title })}</p>
        <Link className="btn" to={to}>
          {t('openDocument')}
        </Link>
      </div>
    )
  }
  if (!event.ref && !event.url) return <EmptyState compact icon="link" title={t('noSource')} />
  return (
    <div className="stack">
      <p>
        {event.ref?.label || event.title}
        {event.ref && <span className="tiny muted"> · {t(`refTypes.${event.ref.type}`, { defaultValue: event.ref.type })}</span>}
      </p>
      {event.url && (
        <Link className="btn" to={event.url}>
          {t('common:actions.open')}
        </Link>
      )}
    </div>
  )
}

export function TimelineNotes({ event, canWrite }: { event: TimelineEvent; canWrite: boolean }) {
  const { t } = useTranslation('timeline')
  if (!event.ref) return <EmptyState compact icon="note" title={t('noNotes')} />
  return <NotesPanel key={`${event.ref.type}:${event.ref.id}`} targetType={event.ref.type} targetId={event.ref.id} canWrite={canWrite} compact />
}
