import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatBytes, formatDateTime, formatNumber } from '@/core/format'
import { Badge, Button, Dialog, Field, Input, Select, Table } from '@/core/ui'
import { commitImport, invalidateJournal, previewImport, type ImportFormat, type JournalImportPreview } from './api'

export function JournalImport({ personId, onClose, onImported }: { personId: string; onClose: () => void; onImported: () => void }) {
  const { t } = useTranslation('journal')
  const client = useQueryClient()
  const [format, setFormat] = useState<ImportFormat>('apple-health')
  const [file, setFile] = useState<File | null>(null)
  const preview = useMutation({ mutationFn: () => previewImport(file!, personId, format) })
  const commit = useMutation({
    mutationFn: () => commitImport(file!, personId, format),
    onSuccess: async () => { await invalidateJournal(client); onImported() },
  })
  const busy = preview.isPending || commit.isPending
  const reset = () => { preview.reset(); commit.reset() }
  const info = preview.data
  const result = commit.data
  return (
    <Dialog open title={t('import.title')} width={760} onClose={() => { if (!busy) onClose() }}
      footer={<><Button variant="ghost" onClick={onClose} disabled={busy}>{t(result ? 'common:actions.close' : 'common:actions.cancel')}</Button>{!result && <>
        <Button onClick={() => preview.mutate()} busy={preview.isPending} disabled={!file || busy}>{t('import.preview')}</Button>
        <Button variant="primary" icon="upload" onClick={() => commit.mutate()} busy={commit.isPending} disabled={!info || info.newCount === 0 || busy}>{t('import.commit', { count: info?.newCount ?? 0 })}</Button>
      </>}</>}>
      <div className="stack">
        <p className="small muted">{t('import.intro')}</p>
        <Field label={t('import.format')}>
          <Select value={format} disabled={busy || Boolean(result)} options={[{ value: 'apple-health', label: t('import.apple') }, { value: 'health-connect', label: t('import.android') }]} onChange={(e) => { setFormat(e.target.value as ImportFormat); setFile(null); reset() }} />
        </Field>
        <Field label={t('import.file')} hint={t(`import.hint.${format}`)}>
          <Input key={format} type="file" accept={format === 'apple-health' ? '.xml,.zip,application/xml,text/xml,application/zip' : '.json,application/json'} disabled={busy || Boolean(result)} onChange={(e) => { setFile(e.target.files?.[0] ?? null); reset() }} />
        </Field>
        {file && <p className="tiny muted">{file.name} · {formatBytes(file.size)}</p>}
        {result ? <section className="journal-import-result" role="status">
          <h3>{t('import.complete')}</h3>
          <p>{t('import.created', { count: result.createdCount })}</p>
          <p className="muted small">{t('import.skipped', { duplicate: result.duplicateCount, invalid: result.invalidCount, ignored: result.ignoredCount })}</p>
        </section> : info ? <>
          <div className="journal-import-stats">
            {([['total', info.total], ['new', info.newCount], ['duplicate', info.duplicateCount], ['invalid', info.invalidCount], ['ignored', info.ignoredCount]] as const).map(([label, count]) => <div key={label} className="card journal-count"><strong className="num">{formatNumber(count, 0)}</strong><span className="small muted">{t(`import.counts.${label}`)}</span></div>)}
          </div>
          {info.items.length < info.total && <p className="tiny muted">{t('import.previewLimited', { count: info.items.length, total: info.total })}</p>}
          {info.items.length > 0 ? <div className="journal-preview-table"><Table<JournalImportPreview['items'][number]>
            rows={info.items} rowKey={(item) => `${item.sourceRef ?? ''}:${item.startAt ?? ''}:${item.title}:${info.items.indexOf(item)}`} dense caption={t('import.previewTitle')}
            columns={[
              { key: 'title', header: t('fields.title'), render: (item) => <><strong>{item.title}</strong><div className="tiny muted">{t(`kinds.${item.kind}`)}</div></> },
              { key: 'start', header: t('fields.start'), render: (item) => formatDateTime(item.startAt) },
              { key: 'end', header: t('fields.end'), render: (item) => formatDateTime(item.endAt) },
              { key: 'status', header: t('import.status'), render: (item) => <><Badge tone={item.status === 'new' ? 'info' : item.status === 'invalid' ? 'warn' : 'neutral'}>{t(`import.statuses.${item.status}`)}</Badge>{item.error && <div className="tiny muted">{item.error}</div>}</> },
            ]} />
          </div> : <p className="small muted">{t('import.noItems')}</p>}
          <p className="note-strip small">{t('import.confirmHint')}</p>
        </> : null}
        {(preview.error || commit.error) && <p className="field-error" role="alert">{errorMessage(preview.error ?? commit.error, t)}</p>}
      </div>
    </Dialog>
  )
}
