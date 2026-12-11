import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { ACCEPT, documentKeys, thumbUrl, uploadDocument } from '@/core/documents/api'
import { Button, IconButton, Panel, Select } from '@/core/ui'
import { ecgKeys, linkReport, listDocuments, unlinkReport, type EcgExam } from './api'

export function EcgSources({ exam, canWrite, onOpenOriginal }: { exam: EcgExam; canWrite: boolean; onOpenOriginal?: () => void }) {
  const { t } = useTranslation('ecg')
  const client = useQueryClient()
  const picker = useRef<HTMLInputElement>(null)
  const [choice, setChoice] = useState('')
  const documents = useQuery({ queryKey: ['ecg', 'documents', exam.personId], queryFn: () => listDocuments(exam.personId), enabled: canWrite })
  const mutation = useMutation({
    mutationFn: async (action: { file: File } | { id: string; unlink?: boolean }) => {
      if ('file' in action) {
        const result = await uploadDocument({ file: action.file, personId: exam.personId, kind: 'other', documentDate: exam.performedOn })
        return linkReport(exam.id, result.document.id)
      }
      return action.unlink ? unlinkReport(exam.id, action.id) : linkReport(exam.id, action.id)
    },
    onSuccess: async () => {
      setChoice('')
      await Promise.all([ecgKeys.all, documentKeys.all, ['timeline'], ['thea']].map((queryKey) => client.invalidateQueries({ queryKey })))
    },
  })
  const options = (documents.data?.items ?? []).filter((doc) => !(exam.reports ?? []).some((r) => r.id === doc.id))
    .map((doc) => ({ value: doc.id, label: doc.title || doc.originalFilename }))
  return <Panel title={t('sources.title')} actions={(exam.reports ?? []).length > 0 && onOpenOriginal ? <Button size="small" variant="ghost" icon="document" onClick={onOpenOriginal}>{t('report.openOriginal')}</Button> : undefined}>
    <div className="stack">
      {(exam.reports ?? []).length === 0 && <p className="muted small">{t('sources.empty')}</p>}
      <div className="ecg-report-list">
        {(exam.reports ?? []).map((report) => <div key={report.id} className="ecg-report row">
          <Link className="ecg-report-link row" to={`/documents/${report.id}`}>
            <img className="ecg-report-thumb" src={thumbUrl(report.id, 1, 96)} alt="" loading="lazy" />
            <span>{report.label || report.id}<small className="muted">{t('sources.open')}</small></span>
          </Link>
          {canWrite && <IconButton icon="x" label={t('sources.unlink')} disabled={mutation.isPending} onClick={() => mutation.mutate({ id: report.id, unlink: true })} />}
        </div>)}
      </div>
      {canWrite && <>
        <div className="row wrap">
          <Select aria-label={t('sources.choose')} value={choice} onChange={(e) => setChoice(e.target.value)} placeholder={t('sources.choose')} options={options} />
          <Button icon="link" disabled={!choice} busy={mutation.isPending} onClick={() => mutation.mutate({ id: choice })}>{t('sources.link')}</Button>
          <Button icon="upload" disabled={mutation.isPending} onClick={() => picker.current?.click()}>{t('sources.upload')}</Button>
          <input ref={picker} type="file" accept={ACCEPT} hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) mutation.mutate({ file }); e.target.value = '' }} />
        </div>
        {documents.isError && <p className="field-error">{errorMessage(documents.error, t)}</p>}
      </>}
      {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error, t)}</p>}
    </div>
  </Panel>
}
