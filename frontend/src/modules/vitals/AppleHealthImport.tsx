/** Apple Health import: upload export.zip / export.xml -> background job with progress (streaming parser). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatBytes, formatNumber } from '@/core/format'
import { Badge, Button, Checkbox, FileDrop, LoadingLine } from '@/core/ui'
import { getImport, invalidateVitals, uploadAppleHealth, vitalsError, vitalsKeys, type ImportRecord } from './api'

const TYPES = ['bp', 'pulse', 'resting_pulse', 'weight', 'temperature', 'spo2', 'respiratory_rate', 'height', 'bmi'] as const

export function ImportProgress({ record }: { record: ImportRecord }) {
  const { t } = useTranslation('vitals')
  const progress = record.progress ?? {}
  const bytes = typeof progress.bytes === 'number' ? progress.bytes : 0
  const total = typeof progress.totalBytes === 'number' ? progress.totalBytes : 0
  const percent = total > 0 ? Math.min(100, Math.round((bytes / total) * 100)) : null
  return (
    <div className="stack vit-progress-box" aria-live="polite">
      <div className="row">
        <Badge tone={record.status === 'done' ? 'ok' : 'info'}>{t(`import.jobStatus.${record.status}`)}</Badge>
        <span className="small muted">{record.filename}</span>
      </div>
      {(record.status === 'queued' || record.status === 'running') && (
        <>
          <progress className="vit-progress" max={100} value={percent ?? undefined} aria-label={t('apple.progress')} />
          <p className="tiny muted">
            {percent !== null ? t('apple.percent', { percent, read: formatBytes(bytes), total: formatBytes(total) }) : t('apple.waiting')}
          </p>
        </>
      )}
      <p className="small">
        {t('apple.counts', {
          created: formatNumber(record.createdCount),
          duplicates: formatNumber(record.duplicateCount),
          rejected: formatNumber(record.rejectedCount),
        })}
      </p>
      {record.status === 'failed' && <p className="small">{t('apple.failed', { error: record.error ?? '' })}</p>}
    </div>
  )
}

export function AppleHealthImport({ personId }: { personId: string }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const [types, setTypes] = useState<string[]>([...TYPES])
  const [jobId, setJobId] = useState<string | null>(null)
  const upload = useMutation({
    mutationFn: (file: File) => uploadAppleHealth(personId, file, types.length === TYPES.length ? [] : types),
    onSuccess: (record) => setJobId(record.id),
  })
  const record = useQuery({
    queryKey: vitalsKeys.importRecord(jobId ?? ''),
    queryFn: () => getImport(jobId!),
    enabled: jobId !== null,
    refetchInterval: (query) => (query.state.data && ['queued', 'running'].includes(query.state.data.status) ? 1500 : false),
  })
  const status = record.data?.status
  useEffect(() => {
    if (status === 'done' || status === 'failed') void invalidateVitals(queryClient)
  }, [status, queryClient])

  return (
    <div className="stack">
      <p className="small">{t('apple.intro')}</p>
      <p className="small muted">{t('journal.importHint')} <Link to="/journal">{t('journal.open')}</Link></p>
      <fieldset className="plain-fieldset">
        <legend className="eyebrow">{t('apple.types')}</legend>
        <div className="vit-checks">
          {TYPES.map((type) => (
            <Checkbox
              key={type}
              label={t(`types.${type}`)}
              checked={types.includes(type)}
              onChange={(e) => setTypes(e.target.checked ? [...types, type] : types.filter((x) => x !== type))}
            />
          ))}
        </div>
        <p className="tiny muted">{t('apple.heartRateHint')}</p>
      </fieldset>
      {!jobId && (
        <FileDrop
          multiple={false}
          accept=".zip,.xml,application/zip,text/xml,application/xml"
          label={t('apple.dropLabel')}
          hint={t('apple.dropHint')}
          disabled={upload.isPending || types.length === 0}
          onFiles={(files) => files[0] && upload.mutate(files[0])}
        />
      )}
      {upload.isPending && <LoadingLine label={t('apple.uploading')} />}
      {upload.error && (
        <p className="field-error" role="alert">
          {vitalsError(upload.error, t)}
        </p>
      )}
      {record.data && <ImportProgress record={record.data} />}
      {(status === 'done' || status === 'failed') && (
        <Button
          size="small"
          onClick={() => {
            setJobId(null)
            upload.reset()
          }}
        >
          {t('apple.another')}
        </Button>
      )}
    </div>
  )
}
