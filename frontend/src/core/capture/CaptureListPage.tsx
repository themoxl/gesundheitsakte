/**
 * Review queue overview (`/capture`): captures of the active person with status filter, plus
 * "Aus Dokument erfassen" (AI extraction with egress preview for cloud providers).
 */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Checkbox, EmptyState, LoadingLine, Panel, PersonBadge, StatusChip, Table, type Tone } from '@/core/ui'
import {
  CAPTURE_STATUSES,
  captureKeys,
  getCounts,
  kindLabel,
  listCaptures,
  listDocuments,
  listSchemas,
  type Capture,
  type CaptureStatus,
} from './api'
import { ExtractPanel } from './ExtractPanel'
import './capture.css'

export function statusTone(capture: Pick<Capture, 'status' | 'hasExtraction'>): Tone {
  switch (capture.status) {
    case 'review':
      return capture.hasExtraction ? 'ki' : 'neutral'
    case 'applied':
      return 'ok'
    case 'extracting':
    case 'error':
    case 'pending':
      return 'info' // technical states, never danger (design.md §1.6)
    default:
      return 'neutral'
  }
}

export default function CaptureListPage() {
  const { t, i18n } = useTranslation('capture')
  const navigate = useNavigate()
  const { person, personId, persons } = useActivePerson()
  const [status, setStatus] = useState<CaptureStatus | null>('review')
  const [allPersons, setAllPersons] = useState(false)
  const scope = allPersons ? null : personId

  const schemas = useQuery({ queryKey: captureKeys.schemas, queryFn: listSchemas, staleTime: 300_000 })
  const counts = useQuery({ queryKey: captureKeys.counts(scope), queryFn: () => getCounts(scope) })
  const captures = useQuery({
    queryKey: captureKeys.list(scope, status),
    queryFn: () => listCaptures({ personId: scope, status }),
    refetchInterval: (query) => (query.state.data?.items.some((c) => c.status === 'extracting') ? 2000 : false),
  })
  const documents = useQuery({ queryKey: captureKeys.documents(scope), queryFn: () => listDocuments(scope), staleTime: 60_000 })
  const docTitle = (id: string | null) => {
    if (!id) return t('list.manual')
    const doc = documents.data?.items.find((d) => d.id === id)
    return doc ? doc.title || doc.originalFilename : '–'
  }

  useTheaContext({
    module: 'capture',
    screen: 'list',
    personId: scope,
    entities: (captures.data?.items ?? []).slice(0, 50).map((c) => ({ type: 'capture', id: c.id, label: kindLabel(schemas.data, c.kind, i18n.language) })),
    viewText: `${t('nav.title')} › ${status ? t(`status.${status}`) : t('status.all')}`,
  })

  const countFor = (s: CaptureStatus | null): number | undefined => {
    if (!counts.data) return undefined
    if (s === 'review' || s === 'extracting' || s === 'error') return counts.data[s] ?? 0
    return undefined
  }

  return (
    <Page title={t('nav.title')} actions={person && !allPersons ? <PersonBadge name={person.displayName} color={person.color} /> : undefined}>
      <div className="cap-layout">
        <section className="cap-main" aria-label={t('list.title')}>
          <div className="toolbar">
            <div className="row wrap" role="group" aria-label={t('list.filter')}>
              {CAPTURE_STATUSES.map((s) => (
                <StatusChip key={s} tone={s === 'review' ? 'ki' : s === 'applied' ? 'ok' : s === 'discarded' ? 'neutral' : 'info'} pressed={status === s} count={countFor(s)} onClick={() => setStatus(s)}>
                  {t(`status.${s}`)}
                </StatusChip>
              ))}
              <StatusChip tone="all" pressed={status === null} onClick={() => setStatus(null)}>
                {t('status.all')}
              </StatusChip>
            </div>
            {persons.length > 1 && <Checkbox label={t('list.allPersons')} checked={allPersons} onChange={(e) => setAllPersons(e.target.checked)} />}
          </div>
          {captures.isPending ? (
            <LoadingLine label={t('common:state.loading')} />
          ) : (
            <Table<Capture>
              caption={t('list.title')}
              rows={captures.data?.items ?? []}
              rowKey={(c) => c.id}
              onRowClick={(c) => navigate(`/capture/${c.id}`)}
              empty={
                <EmptyState
                  compact
                  icon="clipboard"
                  title={status === 'review' ? t('list.emptyReview') : t('list.empty')}
                  text={t('list.emptyHint')}
                />
              }
              columns={[
                {
                  key: 'status',
                  header: t('list.status'),
                  render: (c) => (
                    <Badge tone={statusTone(c)}>
                      {c.status === 'review' && c.hasExtraction ? t('status.reviewAi') : t(`status.${c.status}`)}
                    </Badge>
                  ),
                },
                { key: 'kind', header: t('list.kind'), render: (c) => kindLabel(schemas.data, c.kind, i18n.language) },
                {
                  key: 'person',
                  header: t('list.person'),
                  render: (c) => {
                    const owner = persons.find((p) => p.id === c.personId)
                    return owner ? <PersonBadge name={owner.displayName} color={owner.color} /> : '–'
                  },
                },
                { key: 'document', header: t('list.document'), render: (c) => docTitle(c.documentId) },
                { key: 'created', header: t('list.created'), render: (c) => formatDateTime(c.createdAt) },
              ]}
            />
          )}
        </section>
        <aside className="cap-aside">
          <Panel title={t('extract.title')}>
            {person ? <ExtractPanel personId={person.id} schemas={schemas.data ?? []} /> : <p className="muted small">{t('extract.noPerson')}</p>}
          </Panel>
        </aside>
      </div>
    </Page>
  )
}
