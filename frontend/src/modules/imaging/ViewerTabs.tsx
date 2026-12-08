/** Right sidebar tabs of the viewer: Info (study/series/DICOM tags) and Befund (linked reports + own summary). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatBytes, formatDate, formatNumber } from '@/core/format'
import { Button, EmptyState, Field, IconButton, KeyValue, LoadingLine, Select, Textarea, useToast } from '@/core/ui'
import {
  getDocumentText,
  getSeriesInfo,
  imagingError,
  imagingKeys,
  linkReport,
  listDocuments,
  listStudyLinks,
  putSummary,
  unlink,
  type Review,
  type Series,
  type StudyDetail,
  type StudyLink,
} from './api'
import { photometricLabel, seriesTag } from './SeriesList'

function useDebounced<T>(value: T, ms: number): T {
  const [current, setCurrent] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setCurrent(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return current
}

export function InfoTab({ study, series, index }: { study: StudyDetail; series: Series | null; index: number }) {
  const { t } = useTranslation('imaging')
  const tagIndex = useDebounced(index, 250) // no request per slice while scrolling
  const info = useQuery({
    queryKey: imagingKeys.info(series?.id ?? '', tagIndex),
    queryFn: () => getSeriesInfo(series!.id, tagIndex),
    enabled: series !== null,
    staleTime: 60_000,
  })
  const spacing = series?.pixelSpacing?.length ? series.pixelSpacing.map((v) => formatNumber(v, 2)).join(' × ') + ' mm' : '–'
  return (
    <div className="stack img-tab">
      <section>
        <h3>{t('info.study')}</h3>
        <KeyValue
          items={[
            [t('info.label'), study.label],
            [t('info.date'), study.studyDate ? formatDate(study.studyDate) : '–'],
            [t('info.modalities'), study.modalities.join(' / ') || '–'],
            [t('info.institution'), study.institution ?? '–'],
            [t('info.series'), formatNumber(study.seriesCount)],
            [t('info.images'), formatNumber(study.frameCount)],
            [t('info.presentationStates'), formatNumber(study.presentationStates)],
            [t('info.size'), formatBytes(study.sizeBytes)],
            [
              t('info.folder'),
              <span className="mono" title={t('info.folderHint')}>
                {study.storagePath}
              </span>,
            ],
          ]}
        />
      </section>
      {series ? (
        <section>
          <h3>{t('info.seriesTitle')}</h3>
          <KeyValue
            items={[
              [t('info.label'), series.label],
              [t('info.number'), seriesTag(series, t)],
              [t('info.modality'), series.modality || '–'],
              [t('info.orientation'), series.orientation ? t(`orientation.${series.orientation}`) : '–'],
              [t('info.images'), formatNumber(series.frameCount)],
              [t('info.matrix'), series.rows && series.columns ? `${series.columns} × ${series.rows}` : '–'],
              [t('info.spacing'), spacing],
              [t('info.thickness'), series.sliceThickness ? `${formatNumber(series.sliceThickness, 1)} mm` : '–'],
              [t('info.imageType'), photometricLabel(series, t)],
              ...(series.color
                ? []
                : ([
                    [
                      t('info.window'),
                      series.windowCenter !== null && series.windowWidth !== null
                        ? t('viewer.windowValue', { width: formatNumber(series.windowWidth), center: formatNumber(series.windowCenter) })
                        : t('info.windowAuto'),
                    ],
                    [t('info.voi'), series.voiFunction ?? 'LINEAR'],
                  ] as Array<[string, string]>)),
              [t('info.transferSyntax'), series.transferSyntax ?? '–'],
              [t('info.compressed'), series.compressed ? t('info.yes') : t('info.no')],
              [t('info.order'), t(`info.sort.${series.sortMode}`, { defaultValue: series.sortMode })],
            ]}
          />
        </section>
      ) : null}
      {series ? (
        <section>
          <h3>{t('info.tags', { index: tagIndex + 1 })}</h3>
          {info.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
          {info.isError ? <p className="muted small">{imagingError(info.error, t)}</p> : null}
          {info.data ? (
            <div className="table-wrap img-tags">
              <table className="table dense">
                <caption className="sr-only">{t('info.tags', { index: tagIndex + 1 })}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t('info.keyword')}</th>
                    <th scope="col">{t('info.value')}</th>
                  </tr>
                </thead>
                <tbody>
                  {info.data.tags.map((tag) => (
                    <tr key={tag.tag + tag.keyword}>
                      <th scope="row" className="img-tag-key">
                        {tag.keyword}
                        <span className="tiny mono muted">{tag.tag}</span>
                      </th>
                      <td className="img-tag-value">{tag.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  )
}

function DocumentText({ documentId }: { documentId: string }) {
  const { t } = useTranslation('imaging')
  const text = useQuery({ queryKey: imagingKeys.documentText(documentId), queryFn: () => getDocumentText(documentId), staleTime: 300_000 })
  if (text.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (text.isError) return <p className="muted small">{imagingError(text.error, t)}</p>
  const body = text.data.pages.map((p) => p.text).join('\n\n').trim()
  return body ? <pre className="img-report-text">{body}</pre> : <p className="muted small">{t('report.noText')}</p>
}

function LinkItem({ link, canWrite, onRemove, busy }: { link: StudyLink; canWrite: boolean; onRemove: () => void; busy: boolean }) {
  const { t } = useTranslation('imaging')
  return (
    <li className="img-report" data-available={link.available || undefined}>
      <div className="row img-report-head">
        <div className="img-report-title">
          <strong className={link.available ? undefined : 'muted'}>{link.available ? link.label : t('report.unavailable')}</strong>
          <span className="muted tiny">
            {t(`report.types.${link.type}`, { defaultValue: link.type })} · {t(`report.relations.${link.relation}`, { defaultValue: link.relation })}
          </span>
        </div>
        {link.available && link.url ? (
          <Link className="text-btn" to={link.url}>
            {t('common:actions.open')}
          </Link>
        ) : null}
        {canWrite ? <IconButton icon="x" label={t('report.remove')} onClick={onRemove} disabled={busy} /> : null}
      </div>
      {link.available && link.type === 'document' ? (
        <details className="img-report-details">
          <summary className="small">{t('report.showText')}</summary>
          <DocumentText documentId={link.id} />
        </details>
      ) : null}
    </li>
  )
}

/** "Eigene Zusammenfassung": the user's own words about the study (not a medical report). */
export function OwnSummary({
  studyId,
  review,
  canWrite,
  draft,
  onDraft,
}: {
  studyId: string
  review: Review | undefined
  canWrite: boolean
  draft: string | null
  onDraft: (value: string | null) => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const saved = review?.summary ?? ''
  const value = draft ?? saved
  const save = useMutation({
    mutationFn: () => putSummary(studyId, value),
    onSuccess: async (data) => {
      queryClient.setQueryData(imagingKeys.review(studyId), data)
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      onDraft(null)
      notify(t('summary.saved'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  return (
    <section className="img-own-summary" aria-labelledby="img-own-summary-title">
      <h3 id="img-own-summary-title">{t('summary.own')}</h3>
      {canWrite ? (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Field label={t('summary.label')} hint={t('summary.hint')}>
            <Textarea rows={6} value={value} maxLength={20000} onChange={(e) => onDraft(e.target.value)} placeholder={t('summary.placeholder')} />
          </Field>
          <div className="row">
            <Button type="submit" size="small" variant="primary" disabled={value.trim() === saved} busy={save.isPending}>
              {t('common:actions.save')}
            </Button>
            {draft !== null && draft !== saved ? (
              <Button size="small" variant="ghost" onClick={() => onDraft(null)}>
                {t('common:actions.cancel')}
              </Button>
            ) : null}
            <span className="spacer" />
            {review?.summaryUpdatedAt ? <span className="tiny muted">{t('summary.updated', { when: formatDate(review.summaryUpdatedAt) })}</span> : null}
          </div>
        </form>
      ) : saved ? (
        <p className="img-report-text">{saved}</p>
      ) : (
        <p className="muted small">{t('summary.none')}</p>
      )}
    </section>
  )
}

export function ReportTab({
  study,
  personId,
  canWrite,
  review,
  summaryDraft,
  onSummaryDraft,
}: {
  study: StudyDetail
  personId: string | null
  canWrite: boolean
  review: Review | undefined
  summaryDraft: string | null
  onSummaryDraft: (value: string | null) => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const [choice, setChoice] = useState('')
  const links = useQuery({ queryKey: imagingKeys.links(study.id), queryFn: () => listStudyLinks(study.id) })
  const documents = useQuery({
    queryKey: imagingKeys.documents(personId ?? ''),
    queryFn: () => listDocuments(personId!),
    enabled: canWrite && personId !== null,
  })
  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.links(study.id) })
    await queryClient.invalidateQueries({ queryKey: ['imaging', 'studies'] })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const add = useMutation({
    mutationFn: (documentId: string) => linkReport(study.id, documentId),
    onSuccess: async () => {
      setChoice('')
      await invalidate()
      notify(t('report.linked'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const remove = useMutation({
    mutationFn: (linkId: string) => unlink(linkId),
    onSuccess: invalidate,
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const items = links.data?.items ?? []
  const linkedDocs = new Set(items.filter((l) => l.type === 'document').map((l) => l.id))
  const candidates = (documents.data?.items ?? [])
    .filter((d) => !linkedDocs.has(d.id))
    .sort((a, b) => Number(b.kind === 'imaging_report') - Number(a.kind === 'imaging_report'))

  return (
    <div className="stack img-tab">
      <h3>{t('report.title')}</h3>
      {links.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
      {links.isError ? <EmptyState compact error icon="document" title={t('report.loadError')} text={imagingError(links.error, t)} /> : null}
      {links.data && items.length === 0 ? <EmptyState compact icon="document" title={t('report.empty')} text={canWrite ? t('report.emptyHint') : undefined} /> : null}
      {items.length > 0 ? (
        <ul className="img-report-list">
          {items.map((link) => (
            <LinkItem key={link.linkId} link={link} canWrite={canWrite} busy={remove.isPending} onRemove={() => remove.mutate(link.linkId)} />
          ))}
        </ul>
      ) : null}
      {canWrite ? (
        <div className="img-report-add">
          <Select
            aria-label={t('report.choose')}
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
            options={[
              { value: '', label: candidates.length ? t('report.choose') : t('report.noDocuments') },
              ...candidates.map((d) => ({
                value: d.id,
                label: [d.title || d.originalFilename, d.documentDate ? formatDate(d.documentDate) : null].filter(Boolean).join(' · '),
              })),
            ]}
          />
          <Button size="small" onClick={() => choice && add.mutate(choice)} disabled={!choice} busy={add.isPending}>
            {t('report.link')}
          </Button>
        </div>
      ) : null}
      <OwnSummary studyId={study.id} review={review} canWrite={canWrite} draft={summaryDraft} onDraft={onSummaryDraft} />
    </div>
  )
}
