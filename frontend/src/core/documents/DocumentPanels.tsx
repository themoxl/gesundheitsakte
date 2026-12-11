/** Shared right-sidebar content for documents: details (+ metadata edit, links, delete) and extracted text. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { BodyAssignmentSection } from '@/core/body/BodyAssignmentSection'
import { DocumentExtract } from '@/core/capture/ExtractPanel'
import { formatBytes, formatDate, formatDateTime } from '@/core/format'
import { LinkedItems } from '@/core/links'
import { ProviderPicker } from '@/core/providers/ProviderPicker'
import { Badge, Button, DateInput, Dialog, EmptyState, Field, Icon, Input, KeyValue, LoadingLine, Select, useToast } from '@/core/ui'
import {
  DOCUMENT_KINDS,
  documentKeys,
  isProcessing,
  useDocumentText,
  useProvidersLookup,
  type DocumentKind,
  type DocumentKindSuggestion,
  type DocumentRead,
} from './api'
import { DocumentShareActions } from './DocumentShareActions'
import { findMatches, queryTerms, splitHighlights } from './highlight'
import './documents.css'

export function StatusBadge({ doc }: { doc: Pick<DocumentRead, 'status' | 'textSource'> }) {
  const { t } = useTranslation('documents')
  if (doc.status === 'error') return <Badge tone="info">{t('status.error')}</Badge>
  if (isProcessing(doc)) return <Badge tone="neutral">{t(`status.${doc.status}`)}</Badge>
  if (doc.textSource === 'none') return <Badge tone="neutral">{t('status.noText')}</Badge>
  return <Badge tone="ok">{t(`textSource.${doc.textSource}`, { defaultValue: doc.textSource })}</Badge>
}

export function DocumentDetails({
  doc,
  canWrite = true,
  showOpen = false,
  onDeleted,
}: {
  /** A detail response also carries `kindSuggestion` (kind still "other", text suggests one). */
  doc: DocumentRead & { kindSuggestion?: DocumentKindSuggestion | null }
  canWrite?: boolean
  showOpen?: boolean
  onDeleted?: () => void
}) {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const providers = useProvidersLookup()
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [title, setTitle] = useState(doc.title)
  const [kind, setKind] = useState<DocumentKind>(doc.kind)
  const [documentDate, setDocumentDate] = useState<string | null>(doc.documentDate)
  const [providerId, setProviderId] = useState(doc.providerId ?? '')
  const providerName = providers.data?.items.find((p) => p.id === doc.providerId)?.name

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: documentKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['timeline'] })
    await queryClient.invalidateQueries({ queryKey: bodyKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PATCH('/api/v1/documents/{document_id}', {
          params: { path: { document_id: doc.id } },
          body: { title: title.trim(), kind, documentDate, providerId: providerId || null },
        }),
      ),
    onSuccess: async () => {
      await invalidate()
      setEditing(false)
      toast(t('common:state.saved'))
    },
  })
  const acceptKind = useMutation({
    mutationFn: (next: DocumentKind) =>
      unwrap(api.PATCH('/api/v1/documents/{document_id}', { params: { path: { document_id: doc.id } }, body: { kind: next } })),
    onSuccess: async (updated) => {
      setKind(updated.kind)
      await invalidate()
      toast(t('kindSuggestion.accepted', { kind: t(`kinds.${updated.kind}`) }))
    },
  })
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/documents/{document_id}', { params: { path: { document_id: doc.id } } })),
    onSuccess: async () => {
      setConfirmDelete(false)
      await invalidate()
      toast(t('common:state.deleted'))
      onDeleted?.()
    },
  })
  const reprocess = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/documents/{document_id}/reprocess', { params: { path: { document_id: doc.id } } })),
    onSuccess: () => invalidate(),
  })

  if (editing) {
    const submit = (event: FormEvent) => {
      event.preventDefault()
      save.mutate()
    }
    return (
      <form onSubmit={submit}>
        <Field label={t('fields.title')}>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
        </Field>
        <Field label={t('fields.kind')}>
          <Select value={kind} onChange={(e) => setKind(e.target.value as DocumentKind)} options={DOCUMENT_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))} />
        </Field>
        <Field label={t('fields.date')}>
          <DateInput value={documentDate} onValueChange={setDocumentDate} />
        </Field>
        <Field label={t('fields.provider')}>
          <ProviderPicker providerId={providerId} text="" freeText={false} onChange={(choice) => setProviderId(choice.providerId)} />
        </Field>
        <p className="tiny muted">{t('originalUntouched')}</p>
        {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
        <div className="row">
          <Button type="submit" variant="primary" busy={save.isPending}>
            {t('common:actions.save')}
          </Button>
          <Button variant="ghost" onClick={() => setEditing(false)}>
            {t('common:actions.cancel')}
          </Button>
        </div>
      </form>
    )
  }

  return (
    <div className="stack">
      <h3>{doc.title || doc.originalFilename}</h3>
      <div className="row wrap">
        <Badge tone="neutral">{t(`kinds.${doc.kind}`)}</Badge>
        {doc.kindAuto && (
          <Badge tone="info" title={t('kindAuto.hint')}>
            {t('kindAuto.badge')}
          </Badge>
        )}
        <StatusBadge doc={doc} />
      </div>
      {canWrite && doc.kindSuggestion && (
        <div className="note-strip doc-kind-suggestion">
          <span>
            {t('kindSuggestion.text', { kind: t(`kinds.${doc.kindSuggestion.kind}`) })}
            <span className="tiny muted"> {t('kindSuggestion.cues', { cues: doc.kindSuggestion.cues.join(', ') })}</span>
          </span>
          <Button size="small" busy={acceptKind.isPending} onClick={() => doc.kindSuggestion && acceptKind.mutate(doc.kindSuggestion.kind)}>
            {t('kindSuggestion.accept')}
          </Button>
        </div>
      )}
      {acceptKind.error && <p className="field-error">{errorMessage(acceptKind.error, t)}</p>}
      {doc.status === 'error' && <p className="note-strip warning"><span>{doc.error ?? t('status.error')}</span></p>}
      <KeyValue
        items={[
          [t('fields.date'), formatDate(doc.documentDate)],
          [t('fields.provider'), providerName ?? '–'],
          [t('fields.pages'), doc.pageCount || '–'],
          [t('fields.file'), doc.originalFilename],
          [t('fields.size'), formatBytes(doc.sizeBytes)],
          [t('fields.textSource'), t(`textSource.${doc.textSource}`, { defaultValue: doc.textSource })],
          [t('fields.uploaded'), formatDateTime(doc.createdAt)],
          [t('fields.sha256'), <span className="mono">{doc.sha256.slice(0, 16)}…</span>],
        ]}
      />
      {canWrite && doc.status === 'ready' && (
        <section className="stack doc-extract" aria-label={t('extract.title')}>
          <h4>{t('extract.title')}</h4>
          <DocumentExtract personId={doc.personId} documentId={doc.id} />
        </section>
      )}
      <div className="row wrap">
        {showOpen && (
          <Link className="btn primary" to={`/documents/${doc.id}`}>
            {t('common:actions.open')}
          </Link>
        )}
        <DocumentShareActions url={doc.fileUrl} filename={doc.originalFilename} mime={doc.mime} title={doc.title || doc.originalFilename} />
        {canWrite && (
          <Button icon="pencil" onClick={() => setEditing(true)}>
            {t('common:actions.edit')}
          </Button>
        )}
      </div>
      {canWrite && (
        <div className="row wrap">
          <Button variant="ghost" size="small" icon="refresh" busy={reprocess.isPending} disabled={isProcessing(doc)} onClick={() => reprocess.mutate()}>
            {t('reprocess')}
          </Button>
          <span className="spacer" />
          <Button variant="danger" size="small" icon="trash" onClick={() => setConfirmDelete(true)}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
      <LinkedItems type="document" id={doc.id} canWrite={canWrite} personId={doc.personId} />
      <BodyAssignmentSection refType="document" refId={doc.id} personId={doc.personId} />
      <Dialog
        open={confirmDelete}
        title={t('delete.title')}
        onClose={() => setConfirmDelete(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('delete.confirm')}
            </Button>
          </>
        }
      >
        <p>{t('delete.text', { name: doc.title || doc.originalFilename })}</p>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export interface DocumentTextPanelProps {
  doc: DocumentRead
  /** Prefill of the search-within-text field (e.g. `?q=` from a search hit) */
  initialQuery?: string
  /** Called with a page number when the user jumps to a match (detail page: scroll the viewer) */
  onJump?: (page: number) => void
  /** Page shown in the viewer (its section gets highlighted) */
  activePage?: number
}

export function DocumentTextPanel({ doc, initialQuery = '', onJump, activePage }: DocumentTextPanelProps) {
  const { t } = useTranslation('documents')
  const text = useDocumentText(doc.id, !isProcessing(doc))
  const [query, setQuery] = useState(initialQuery)
  useEffect(() => setQuery(initialQuery), [initialQuery])
  const pages = useMemo(() => (text.data?.pages ?? []).filter((p) => p.text.trim()), [text.data])
  const terms = useMemo(() => queryTerms(query), [query])
  const matches = useMemo(() => new Map(pages.map((p) => [p.pageNo, findMatches(p.text, terms)])), [pages, terms])
  const total = [...matches.values()].reduce((sum, list) => sum + list.length, 0)
  const pagesWithMatches = pages.filter((p) => (matches.get(p.pageNo)?.length ?? 0) > 0)

  if (isProcessing(doc)) return <LoadingLine label={t('status.processing')} />
  if (text.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (text.error) return <EmptyState compact error icon="alert" title={errorMessage(text.error, t)} />
  if (pages.length === 0) return <EmptyState compact icon="document" title={t('text.none')} text={t('text.noneHint')} />

  const jump = (pageNo: number) => {
    onJump?.(pageNo)
    document.getElementById(`doc-text-page-${pageNo}`)?.scrollIntoView?.({ block: 'start' })
  }

  return (
    <div className="doc-text-panel">
      <div className="doc-text-find">
        <label className="search">
          <Icon name="search" />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('text.find')} aria-label={t('text.find')} />
        </label>
        {terms.length > 0 && (
          <p className="tiny muted" role="status">
            {t('text.matches', { count: total })}
          </p>
        )}
        {pagesWithMatches.length > 0 && (
          <div className="row wrap" role="group" aria-label={t('text.jumpTo')}>
            {pagesWithMatches.map((p) => (
              <button key={p.pageNo} type="button" className="text-btn doc-jump" onClick={() => jump(p.pageNo)}>
                {t('text.showPage', { page: p.pageNo, count: matches.get(p.pageNo)?.length ?? 0 })}
              </button>
            ))}
          </div>
        )}
      </div>
      {pages.map((page) => (
        <section
          key={page.pageNo}
          id={`doc-text-page-${page.pageNo}`}
          className="doc-text"
          aria-current={activePage === page.pageNo ? 'page' : undefined}
        >
          <div className="eyebrow">{t('text.page', { page: page.pageNo })}</div>
          {splitHighlights(page.text, matches.get(page.pageNo) ?? []).map((segment, index) =>
            segment.mark ? (
              <mark key={index} className="doc-mark">
                {segment.text}
              </mark>
            ) : (
              <span key={index}>{segment.text}</span>
            ),
          )}
        </section>
      ))}
    </div>
  )
}
