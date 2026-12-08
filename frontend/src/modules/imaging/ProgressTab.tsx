/**
 * "Durchsicht": viewing progress per series (tracked automatically from shown slices), overall progress, the
 * "Umfang der Durchsicht" and the "Notizenspeicher" - JSON backup of all review data of the study (marks, comments,
 * checklist, progress, own summary) with an idempotent merge on load and "zuletzt gesichert".
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Button, EmptyState, LoadingLine, useToast } from '@/core/ui'
import {
  exportReview,
  imagingError,
  imagingKeys,
  importReview,
  resetProgress,
  REVIEW_FORMAT,
  type Progress,
  type Review,
  type ReviewBackup,
  type ReviewImportResult,
  type StudyDetail,
} from './api'
import { StatusMark, seriesShort } from './SeriesList'
import { downloadJson, safeFileName } from './review'

/** Plain-language scope of the review ("Umfang der Durchsicht"). */
export function reviewScope(study: StudyDetail, progress: Progress, review: Review | undefined, t: TFunction): string[] {
  const label = (id: string) => {
    const series = study.series.find((s) => s.id === id)
    return series ? seriesShort(series, t) : id
  }
  const complete = progress.series.filter((s) => s.status === 'complete').map((s) => label(s.seriesId))
  const partial = progress.series.filter((s) => s.status === 'viewed').map((s) => t('progress.scope.partialItem', { series: label(s.seriesId), viewed: s.viewedCount, total: s.frameCount }))
  const unseen = progress.series.filter((s) => s.status === 'unseen').map((s) => label(s.seriesId))
  const lines = [
    t('progress.scope.frames', { viewed: progress.framesViewed, total: progress.framesTotal, series: progress.seriesViewed, seriesTotal: progress.seriesTotal }),
  ]
  if (complete.length) lines.push(t('progress.scope.complete', { list: complete.join(', ') }))
  if (partial.length) lines.push(t('progress.scope.partial', { list: partial.join(', ') }))
  if (unseen.length) lines.push(t('progress.scope.unseen', { list: unseen.join(', ') }))
  if (review) {
    lines.push(
      t('progress.scope.notes', {
        marks: review.markCount,
        comments: review.commentCount,
        answered: review.checklistTotal - review.checklistOpen,
        questions: review.checklistTotal,
      }),
    )
  }
  return lines
}

function importSummary(result: ReviewImportResult, t: TFunction): string {
  const sum = (key: 'added' | 'updated' | 'unchanged') =>
    result.marks[key] + result.comments[key] + result.checklist[key] + result.progress[key] + result.summary[key]
  return t('backup.imported', { added: sum('added'), updated: sum('updated'), unchanged: sum('unchanged'), skipped: result.skipped })
}

export function ProgressTab({
  study,
  progress,
  review,
  loading,
  canWrite,
  onSelectSeries,
}: {
  study: StudyDetail
  progress: Progress | undefined
  review: Review | undefined
  loading: boolean
  canWrite: boolean
  onSelectSeries: (id: string) => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const fileRef = useRef<HTMLInputElement>(null)
  const [confirmReset, setConfirmReset] = useState(false)
  const [lastImport, setLastImport] = useState<string | null>(null)

  const refreshAll = async () => {
    for (const key of [imagingKeys.marks, imagingKeys.comments, imagingKeys.checklist, imagingKeys.progress, imagingKeys.review]) {
      await queryClient.invalidateQueries({ queryKey: key(study.id) })
    }
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  const backup = useMutation({
    mutationFn: () => exportReview(study.id),
    onSuccess: async (bundle) => {
      const day = (bundle.exportedAt ?? new Date().toISOString()).slice(0, 10)
      downloadJson(`durchsicht-${safeFileName(study.label)}-${day}.json`, bundle)
      await queryClient.invalidateQueries({ queryKey: imagingKeys.review(study.id) })
      notify(t('backup.saved'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const restore = useMutation({
    mutationFn: async (file: File) => {
      let data: unknown
      try {
        data = JSON.parse(await file.text())
      } catch {
        throw new ApiError(400, 'review_file_invalid', 'Not a JSON file')
      }
      if (!data || typeof data !== 'object' || (data as { format?: unknown }).format !== REVIEW_FORMAT) {
        throw new ApiError(400, 'review_file_invalid', 'Not a review backup')
      }
      return importReview(study.id, data as ReviewBackup)
    },
    onSuccess: async (result) => {
      const text = importSummary(result, t)
      setLastImport(text)
      await refreshAll()
      notify(text)
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const reset = useMutation({
    mutationFn: () => resetProgress(study.id),
    onSuccess: async () => {
      setConfirmReset(false)
      await queryClient.invalidateQueries({ queryKey: imagingKeys.progress(study.id) })
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const percent = progress && progress.framesTotal ? Math.round((progress.framesViewed / progress.framesTotal) * 100) : 0

  return (
    <div className="stack img-tab">
      <section aria-labelledby="img-progress-title">
        <h3 id="img-progress-title">{t('progress.title')}</h3>
        {loading || !progress ? <LoadingLine label={t('common:state.loading')} /> : null}
        {progress ? (
          <>
            <div className="img-progress-line">
              <progress max={progress.framesTotal || 1} value={progress.framesViewed} aria-label={t('progress.barLabel')} />
              <span className="small num">{t('progress.percent', { percent })}</span>
            </div>
            <p className="small">
              {t('progress.summary', { viewed: progress.seriesViewed, complete: progress.seriesComplete, total: progress.seriesTotal })}
            </p>
            {!canWrite ? <p className="muted tiny">{t('progress.readOnly')}</p> : null}
            {progress.series.length === 0 ? <EmptyState compact icon="scan" title={t('series.none')} /> : null}
            <ul className="img-progress-list" aria-label={t('progress.perSeries')}>
              {progress.series.map((item) => {
                const series = study.series.find((s) => s.id === item.seriesId)
                const status = t(`progress.status.${item.status}`)
                return (
                  <li key={item.seriesId}>
                    <button type="button" className="img-progress-item" onClick={() => onSelectSeries(item.seriesId)}>
                      <StatusMark status={item.status} label={status} />
                      <span className="img-progress-name">{series ? seriesShort(series, t) : item.seriesId}</span>
                      <span className="tiny muted num">
                        {item.viewedCount}/{item.frameCount}
                      </span>
                      <span className="img-mini-bar" aria-hidden="true">
                        <span style={{ width: `${item.frameCount ? Math.round((item.viewedCount / item.frameCount) * 100) : 0}%` }} />
                      </span>
                      <span className="sr-only">{status}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </>
        ) : null}
      </section>
      {progress ? (
        <section aria-labelledby="img-scope-title">
          <h3 id="img-scope-title">{t('progress.scope.title')}</h3>
          <ul className="img-scope small">
            {reviewScope(study, progress, review, t).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {canWrite && progress.seriesViewed > 0 ? (
            confirmReset ? (
              <div className="row img-wrap-row">
                <span className="small">{t('progress.resetConfirm')}</span>
                <Button size="small" variant="danger" onClick={() => reset.mutate()} busy={reset.isPending}>
                  {t('progress.reset')}
                </Button>
                <Button size="small" variant="ghost" onClick={() => setConfirmReset(false)}>
                  {t('common:actions.cancel')}
                </Button>
              </div>
            ) : (
              <Button size="small" variant="ghost" onClick={() => setConfirmReset(true)}>
                {t('progress.reset')}
              </Button>
            )
          ) : null}
        </section>
      ) : null}
      <section aria-labelledby="img-backup-title" className="img-backup">
        <h3 id="img-backup-title">{t('backup.title')}</h3>
        <p className="small muted">{t('backup.intro')}</p>
        <p className="small" data-testid="last-backup">
          {review?.exportedAt ? t('backup.last', { when: formatDateTime(review.exportedAt) }) : t('backup.never')}{' '}
          {review?.changedSinceExport ? <Badge tone="warn">{t('backup.changed')}</Badge> : review?.exportedAt ? <Badge tone="ok">{t('backup.upToDate')}</Badge> : null}
        </p>
        <div className="row img-wrap-row">
          <Button variant="primary" size="small" icon="download" onClick={() => backup.mutate()} busy={backup.isPending}>
            {t('backup.save')}
          </Button>
          {canWrite ? (
            <Button size="small" icon="upload" onClick={() => fileRef.current?.click()} busy={restore.isPending}>
              {t('backup.load')}
            </Button>
          ) : null}
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            hidden
            data-testid="backup-file"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) restore.mutate(file)
              e.target.value = ''
            }}
          />
        </div>
        {lastImport ? (
          <p className="small" role="status">
            {lastImport}
          </p>
        ) : null}
        <p className="muted tiny">{t('backup.mergeHint')}</p>
      </section>
    </div>
  )
}
