/**
 * "KI-Zusammenfassung" at the top of a document's notes tab (backend `app/core/documents/summary.py`).
 * A few sentences on what the document is, plus key points that each carry a literal quote and its page.
 * Local provider: one click. Cloud provider: egress preview first (exactly that package is sent).
 * The summary runs as a job; the card polls while it is queued/running. Read-only users only see it.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap, type Schemas } from '@/core/api'
import { aiErrorMessage, useEgressPreview } from '@/core/ai'
import { formatDateTime } from '@/core/format'
import { NotesPanel } from '@/core/notes'
import { Badge, Button, Icon, LoadingLine } from '@/core/ui'
import { documentKeys, isProcessing, type DocumentRead } from './api'
import './documents.css'

export type DocumentSummaryState = Schemas['DocumentSummaryState']
export type DocumentSummaryRead = Schemas['DocumentSummaryRead']

const isRunning = (summary: DocumentSummaryRead | null | undefined) => summary?.state === 'queued' || summary?.state === 'running'

/** Lower case, no quote marks or final punctuation, single spaces - to see whether a quote already sits in the text. */
const plain = (value: string) =>
  value
    .toLowerCase()
    .replace(/[„“”"‚‘’«»]/g, '')
    .replace(/\s+/g, ' ')
    .replace(/[.;:,!?\s]+$/, '')
    .trim()

/** Models often repeat the quote inside the key point; then only the page link is shown below it. */
export const quoteInText = (text: string, quote: string) => plain(quote).length > 0 && plain(text).includes(plain(quote))

export function useDocumentSummary(doc: Pick<DocumentRead, 'id' | 'status'>) {
  return useQuery({
    queryKey: documentKeys.summary(doc.id),
    queryFn: () => unwrap(api.GET('/api/v1/documents/{document_id}/summary', { params: { path: { document_id: doc.id } } })),
    enabled: !isProcessing(doc),
    refetchInterval: (query) => (isRunning(query.state.data?.summary) ? 1500 : false),
  })
}

export interface DocumentSummaryCardProps {
  doc: DocumentRead
  canWrite?: boolean
  /** Detail page: show the quoted page in the viewer */
  onJump?: (page: number) => void
}

export function DocumentSummaryCard({ doc, canWrite = false, onJump }: DocumentSummaryCardProps) {
  const { t } = useTranslation('documents')
  const queryClient = useQueryClient()
  const egress = useEgressPreview()
  const query = useDocumentSummary(doc)
  const state = query.data
  const summary = state?.summary ?? null
  const params = { params: { path: { document_id: doc.id } } }

  const refresh = () => queryClient.invalidateQueries({ queryKey: documentKeys.summary(doc.id) })
  const create = useMutation({
    mutationFn: async () => {
      let body: Schemas['DocumentSummaryStart'] = {}
      if (state?.ai.requiresPreview) {
        const preview = await egress.confirm(async () => (await unwrap(api.POST('/api/v1/documents/{document_id}/summary/preview', params))).preview)
        if (!preview) return null
        body = { previewId: preview.id, previewSha256: preview.sha256 }
      }
      return unwrap(api.POST('/api/v1/documents/{document_id}/summary', { ...params, body }))
    },
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/documents/{document_id}/summary', params)),
    onSettled: refresh,
  })

  if (isProcessing(doc) || query.isPending) return null
  if (query.error || !state?.ai) return null // the notes below stay usable; the card is optional

  const ai = state.ai
  const canCreate = canWrite && state.hasText && ai.available
  const running = isRunning(summary) || create.isPending
  const ready = summary?.state === 'ready'
  const errorCode = summary?.state === 'error' ? (summary.error ?? 'error') : null
  const busy = create.isPending || egress.busy

  const jobError = (code: string) =>
    t(`summary.errors.${code}`, { defaultValue: '' }) || t(`ai:errors.${code}`, { defaultValue: '' }) || t('summary.errors.generic', { code })

  const createButton = (label: string, variant: 'primary' | 'ghost' = 'primary') => (
    <Button variant={variant} size="small" icon={ready ? 'refresh' : 'sparkle'} busy={busy} disabled={running} onClick={() => create.mutate()}>
      {label}
    </Button>
  )

  return (
    <section className="doc-summary" aria-label={t('summary.title')} aria-busy={running}>
      <div className="doc-summary-head">
        <Icon name="sparkle" />
        <h4>{t('summary.title')}</h4>
        <Badge tone="ki">{t('summary.badge')}</Badge>
      </div>

      {running && <LoadingLine label={t('summary.running')} />}

      {!running && ready && summary && (
        <>
          {summary.summary && <p className="doc-summary-text">{summary.summary}</p>}
          {summary.points.length > 0 && (
            <ul className="doc-summary-points" aria-label={t('summary.points')}>
              {summary.points.map((point, index) => (
                <li key={index}>
                  <span>{point.text}</span>
                  {point.quote && (
                    <blockquote className="doc-summary-quote">
                      {!quoteInText(point.text, point.quote) && <span>„{point.quote}“</span>}
                      {point.page != null &&
                        (onJump ? (
                          <button type="button" className="text-btn" title={t('summary.jump', { page: point.page })} onClick={() => onJump(point.page!)}>
                            {t('summary.page', { page: point.page })}
                          </button>
                        ) : (
                          <span className="muted">{t('summary.page', { page: point.page })}</span>
                        ))}
                    </blockquote>
                  )}
                </li>
              ))}
            </ul>
          )}
          {summary.warnings.map((warning) => (
            <p key={warning} className="note-strip info tiny">
              <span>{warning}</span>
            </p>
          ))}
          {summary.stale && (
            <p className="note-strip info tiny">
              <span>{t('summary.stale')}</span>
            </p>
          )}
          <p className="tiny muted doc-summary-meta">
            {t('summary.meta', { model: summary.model || summary.provider, date: formatDateTime(summary.updatedAt) })} ·{' '}
            {summary.isLocal ? t('summary.local') : t('summary.cloud')}
            <br />
            {t('summary.disclaimer')}
          </p>
          {canWrite && (
            <div className="row wrap">
              {canCreate && createButton(t('summary.recreate'), 'ghost')}
              <span className="spacer" />
              <Button variant="ghost" size="small" icon="trash" busy={remove.isPending} onClick={() => remove.mutate()}>
                {t('summary.remove')}
              </Button>
            </div>
          )}
        </>
      )}

      {!running && !ready && (
        <>
          {errorCode ? (
            <p className="note-strip info tiny">
              <span>{jobError(errorCode)}</span>
            </p>
          ) : (
            <p className="tiny muted">{canWrite ? t('summary.intro') : t('summary.readOnly')}</p>
          )}
          {canWrite && !state.hasText && <p className="tiny muted">{t('summary.noText')}</p>}
          {canWrite && state.hasText && ai.blocked && <p className="tiny muted">{t('summary.blocked')}</p>}
          {canWrite && state.hasText && !ai.available && !ai.blocked && (
            <p className="tiny muted">
              {t('summary.aiOff')} <Link to="/settings?tab=module-ai">{t('summary.aiSettings')}</Link>
            </p>
          )}
          {canCreate && (
            <div className="row wrap">
              {createButton(errorCode ? t('summary.retry') : t('summary.create'))}
              {ai.requiresPreview && <span className="tiny muted">{t('summary.cloudHint')}</span>}
            </div>
          )}
        </>
      )}

      {(create.error || remove.error) && <p className="field-error">{aiErrorMessage(create.error ?? remove.error, t)}</p>}
      {egress.dialog}
    </section>
  )
}

/** Notes tab of a document: AI summary on top, the user's notes below. */
export function DocumentNotesTab({ doc, canWrite = false, onJump }: DocumentSummaryCardProps) {
  return (
    <div className="doc-notes-tab">
      <DocumentSummaryCard doc={doc} canWrite={canWrite} onJump={onJump} />
      <NotesPanel targetType="document" targetId={doc.id} canWrite={canWrite} />
    </div>
  )
}
