import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { ACCEPT, documentKeys, thumbUrl, uploadDocument } from '@/core/documents/api'
import { formatDateTime } from '@/core/format'
import { Button, IconButton, KeyValue, Select } from '@/core/ui'
import { attachDocument, detachDocument, invalidateJournal, listDocuments, sourceLabelKey, type JournalEvent } from './api'
import { dateOf } from './time'

function detailValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

export function JournalSources({ event, canWrite }: { event: JournalEvent; canWrite: boolean }) {
  const { t } = useTranslation('journal')
  const client = useQueryClient()
  const picker = useRef<HTMLInputElement>(null)
  const [choice, setChoice] = useState('')
  const documents = useQuery({ queryKey: ['journal', 'documents', event.personId], queryFn: () => listDocuments(event.personId), enabled: canWrite })
  const mutation = useMutation({
    mutationFn: async (action: { file: File } | { id: string; unlink?: boolean }) => {
      if ('file' in action) {
        const result = await uploadDocument({ file: action.file, personId: event.personId, kind: 'other', documentDate: dateOf(event.startAt) })
        await client.invalidateQueries({ queryKey: documentKeys.all })
        return attachDocument(event.id, result.document.id)
      }
      if (action.unlink) return detachDocument(event.id, action.id)
      return attachDocument(event.id, action.id)
    },
    onSettled: async () => {
      setChoice('')
      await invalidateJournal(client)
    },
  })
  const options = (documents.data?.items ?? []).filter((doc) => !(event.documents ?? []).some((d) => d.id === doc.id))
    .map((doc) => ({ value: doc.id, label: doc.title || doc.originalFilename }))
  const metadata = Object.entries(event.details ?? {})
  return <div className="stack journal-sources">
    <KeyValue items={[[t('fields.source'), t(sourceLabelKey(event.source), { defaultValue: event.source })], [t('fields.created'), formatDateTime(event.createdAt)], [t('fields.updated'), formatDateTime(event.updatedAt)]]} />
    {metadata.length > 0 && <details className="journal-metadata"><summary>{t('sources.metadata')}</summary><dl className="journal-raw-kv">
      {metadata.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{detailValue(value)}</dd></div>)}
    </dl></details>}
    <h3>{t('sources.documents')}</h3>
    {(event.documents ?? []).length === 0 && <p className="muted small">{t('sources.empty')}</p>}
    {(event.documents ?? []).map((document) => <div className="journal-attachment row" key={document.id}>
      <Link to={`/documents/${document.id}`} className="journal-attachment-link"><img src={thumbUrl(document.id, 1, 96)} alt="" loading="lazy" /><span>{document.label || document.id}</span></Link>
      {canWrite && <IconButton icon="x" label={t('sources.unlink')} disabled={mutation.isPending} onClick={() => mutation.mutate({ id: document.id, unlink: true })} />}
    </div>)}
    {canWrite && <>
      <FieldlessSelect choice={choice} onChange={setChoice} options={options} disabled={mutation.isPending} label={t('sources.choose')} />
      <div className="row wrap">
        <Button size="small" icon="link" disabled={!choice} busy={mutation.isPending} onClick={() => mutation.mutate({ id: choice })}>{t('sources.link')}</Button>
        <Button size="small" icon="upload" disabled={mutation.isPending} onClick={() => picker.current?.click()}>{t('sources.upload')}</Button>
        <input ref={picker} type="file" accept={ACCEPT} hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) mutation.mutate({ file }); e.target.value = '' }} />
      </div>
      <p className="tiny muted">{t('sources.unlinkHint')}</p>
      {documents.isError && <p className="field-error">{errorMessage(documents.error, t)}</p>}
    </>}
    {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error, t)}</p>}
  </div>
}

function FieldlessSelect({ choice, onChange, options, disabled, label }: { choice: string; onChange: (choice: string) => void; options: Array<{ value: string; label: string }>; disabled: boolean; label: string }) {
  return <Select aria-label={label} value={choice} onChange={(e) => onChange(e.target.value)} placeholder={label} options={options} disabled={disabled} />
}
