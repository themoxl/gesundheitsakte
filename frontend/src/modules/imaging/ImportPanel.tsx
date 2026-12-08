/**
 * DICOM import ("eigenständiger Import"): ZIP, CD folder (webkitdirectory) or single files. Uploads in
 * chunks below the body limit (upload.ts), then follows the import job (`GET /api/v1/jobs/{id}`).
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { formatBytes, formatNumber } from '@/core/format'
import { Button, FileDrop, Panel, useToast } from '@/core/ui'
import { getJob, imagingError, imagingKeys } from './api'
import { uploadDicom, type UploadProgress } from './upload'

interface ImportProgress {
  phase?: string
  total?: number
  processed?: number
  new_instances?: number
  duplicates?: number
  skipped?: number
  errors?: number
  study_ids?: string[]
}

function DirectoryInput({ onFiles, disabled }: { onFiles: (files: File[]) => void; disabled: boolean }) {
  const { t } = useTranslation('imaging')
  const folder = useRef<HTMLInputElement>(null)
  const files = useRef<HTMLInputElement>(null)
  useEffect(() => {
    // not in React's attribute list - set it directly
    folder.current?.setAttribute('webkitdirectory', '')
    folder.current?.setAttribute('directory', '')
  }, [])
  const take = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (picked.length) onFiles(picked)
  }
  return (
    <div className="row img-import-buttons">
      <Button icon="upload" onClick={() => folder.current?.click()} disabled={disabled}>
        {t('import.folder')}
      </Button>
      <Button icon="plus" variant="ghost" onClick={() => files.current?.click()} disabled={disabled}>
        {t('import.files')}
      </Button>
      <input ref={folder} type="file" multiple hidden onChange={take} data-testid="import-folder" />
      <input ref={files} type="file" multiple hidden onChange={take} data-testid="import-files" />
    </div>
  )
}

export function ImportPanel({ personId, onStarted }: { personId: string; onStarted?: () => void }) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const [upload, setUpload] = useState<UploadProgress | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const controller = useRef<AbortController | null>(null)

  const job = useQuery({
    queryKey: imagingKeys.job(jobId ?? ''),
    queryFn: () => getJob(jobId!),
    enabled: jobId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status === 'done' || status === 'failed' || status === 'cancelled' ? false : 1000
    },
  })
  const status = job.data?.status
  const progress = (job.data?.result ?? {}) as ImportProgress

  useEffect(() => {
    if (status !== 'done') return
    void queryClient.invalidateQueries({ queryKey: imagingKeys.all })
    void queryClient.invalidateQueries({ queryKey: ['thea'] })
    notify(t('import.finished', { count: progress.new_instances ?? 0 }))
  }, [status, jobId])

  const start = async (files: File[]) => {
    if (!files.length) return
    setUploadError(null)
    setJobId(null)
    onStarted?.()
    const abort = new AbortController()
    controller.current = abort
    try {
      const result = await uploadDicom(personId, files, { onProgress: setUpload, signal: abort.signal })
      setJobId(result.jobId)
    } catch (error) {
      setUploadError(abort.signal.aborted ? t('import.aborted') : imagingError(error, t))
    } finally {
      setUpload(null)
      controller.current = null
    }
  }

  const busy = upload !== null || status === 'queued' || status === 'running'
  const percent = upload && upload.totalBytes ? Math.round((100 * upload.sentBytes) / upload.totalBytes) : 0

  return (
    <Panel title={t('import.title')} className="img-import">
      <p className="muted small">{t('import.hint')}</p>
      <FileDrop
        accept=".zip,application/zip"
        multiple={false}
        disabled={busy}
        label={t('import.zipLabel')}
        hint={t('import.zipHint')}
        onFiles={(files) => void start(files)}
      />
      <DirectoryInput onFiles={(files) => void start(files)} disabled={busy} />
      {upload ? (
        <div className="img-progress" role="status">
          <div className="row">
            <span className="small">
              {t(`import.uploadPhase.${upload.phase}`)} · {formatBytes(upload.sentBytes)} / {formatBytes(upload.totalBytes)} ·{' '}
              {t('import.filesProgress', { sent: upload.sentFiles, total: upload.totalFiles })}
            </span>
            <span className="spacer" />
            <Button size="small" variant="ghost" onClick={() => controller.current?.abort()}>
              {t('common:actions.cancel')}
            </Button>
          </div>
          <progress max={100} value={percent} aria-label={t('import.uploadProgress')} />
        </div>
      ) : null}
      {jobId && job.data ? (
        <div className="img-progress" role="status" data-status={status}>
          <div className="small">
            {status === 'failed'
              ? t('import.failed')
              : t(`import.phase.${progress.phase ?? 'queued'}`, { defaultValue: progress.phase ?? '' })}
            {progress.total ? ` · ${formatNumber(progress.processed ?? 0)} / ${formatNumber(progress.total)}` : ''}
          </div>
          {status !== 'failed' ? <progress max={progress.total || 1} value={status === 'done' ? progress.total || 1 : progress.processed ?? 0} /> : null}
          {status === 'done' || (progress.processed ?? 0) > 0 ? (
            <p className="tiny muted">
              {t('import.summary', {
                added: progress.new_instances ?? 0,
                duplicates: progress.duplicates ?? 0,
                skipped: progress.skipped ?? 0,
                errors: progress.errors ?? 0,
              })}
            </p>
          ) : null}
          {status === 'failed' ? <p className="img-tech-error small">{job.data.error ?? t('import.failed')}</p> : null}
        </div>
      ) : null}
      {uploadError ? (
        <p className="img-tech-error small" role="alert">
          {uploadError}
        </p>
      ) : null}
    </Panel>
  )
}
