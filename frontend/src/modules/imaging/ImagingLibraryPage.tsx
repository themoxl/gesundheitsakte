/**
 * Imaging library: studies of the active person (thumbnail, date, modalities, counts), import panel,
 * details on the right (rename, delete). Opening a study leads to the viewer.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { BodyFilter, useBodyFilter } from '@/core/body/BodyFilter'
import { formatBytes, formatDate, formatNumber } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, Field, Input, KeyValue, LoadingLine, PersonBadge, useToast } from '@/core/ui'
import { clearFrameCache, deleteStudy, imagingError, imagingKeys, listStudies, updateStudy, type Study } from './api'
import { ImportPanel } from './ImportPanel'
import './imaging.css'

function StudyDetails({ study, canWrite, onDeleted }: { study: Study; canWrite: boolean; onDeleted: () => void }) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const [title, setTitle] = useState(study.title ?? '')
  const [confirm, setConfirm] = useState(false)
  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: imagingKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const rename = useMutation({
    mutationFn: () => updateStudy(study.id, title.trim() || null),
    onSuccess: async () => {
      await invalidate()
      notify(t('common:state.saved'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const remove = useMutation({
    mutationFn: () => deleteStudy(study.id),
    onSuccess: async () => {
      setConfirm(false)
      clearFrameCache()
      await invalidate()
      notify(t('library.deleted'))
      onDeleted()
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  return (
    <div className="stack img-tab">
      {study.thumbnailUrl ? <img className="img-detail-thumb" src={study.thumbnailUrl} alt="" /> : null}
      <KeyValue
        items={[
          [t('info.label'), study.label],
          [t('info.description'), study.description || '–'],
          [t('info.date'), study.studyDate ? formatDate(study.studyDate) : '–'],
          [t('info.modalities'), study.modalities.join(' / ') || '–'],
          [t('info.institution'), study.institution ?? '–'],
          [t('info.series'), formatNumber(study.seriesCount)],
          [t('info.images'), formatNumber(study.frameCount)],
          [t('info.reports'), formatNumber(study.reportCount)],
          [t('info.size'), formatBytes(study.sizeBytes)],
          [
            t('info.folder'),
            <span className="mono" title={t('info.folderHint')}>
              {study.storagePath}
            </span>,
          ],
          [t('info.imported'), formatDate(study.createdAt)],
        ]}
      />
      <Link className="btn primary" to={`/imaging/studies/${study.id}`}>
        {t('library.open')}
      </Link>
      {canWrite ? (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault()
            rename.mutate()
          }}
        >
          <Field label={t('library.titleLabel')} hint={t('library.titleHint')}>
            <Input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder={study.description} />
          </Field>
          <Button type="submit" size="small" busy={rename.isPending}>
            {t('common:actions.save')}
          </Button>
        </form>
      ) : null}
      {canWrite ? (
        <Button variant="danger" size="small" icon="trash" onClick={() => setConfirm(true)}>
          {t('library.delete')}
        </Button>
      ) : null}
      <Dialog
        open={confirm}
        title={t('library.deleteTitle')}
        onClose={() => setConfirm(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('library.deleteConfirm')}
            </Button>
          </>
        }
      >
        <p>{t('library.deleteText', { label: study.label })}</p>
      </Dialog>
    </div>
  )
}

export default function ImagingLibraryPage() {
  const { t } = useTranslation('imaging')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const navigate = useNavigate()
  const personId = person?.id ?? null
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [showImport, setShowImport] = useState(false)

  const studies = useQuery({
    queryKey: imagingKeys.studies(personId ?? ''),
    queryFn: () => listStudies(personId!),
    enabled: personId !== null,
  })
  const items = studies.data?.items ?? []
  const body = useBodyFilter('imaging_study', personId)
  const shown = items.filter((s) => body.matches(s.id))
  const selected = items.find((s) => s.id === selectedId) ?? null
  const selectStudy = (id: string) => {
    setSelectedId(id)
    openContext()
  }

  useTheaContext({
    module: 'imaging',
    screen: 'library',
    personId,
    entities: items.map((s) => ({ type: 'imaging_study', id: s.id, label: s.label })),
    selection: selected ? { type: 'imaging_study', id: selected.id, label: selected.label } : null,
    viewText: t('nav.title'),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const canWrite = person.canWrite ?? false
  const importOpen = canWrite && (showImport || (studies.isSuccess && items.length === 0))

  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {canWrite && items.length > 0 ? (
            <Button icon="upload" size="small" onClick={() => setShowImport((v) => !v)} aria-expanded={showImport}>
              {t('library.import')}
            </Button>
          ) : null}
        </>
      }
    >
      <div className="stack img-library">
        {importOpen ? <ImportPanel personId={person.id} onStarted={() => setShowImport(true)} /> : null}
        {studies.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
        {studies.isError ? <EmptyState compact error icon="scan" title={t('library.loadError')} text={imagingError(studies.error, t)} /> : null}
        {studies.isSuccess && items.length === 0 ? (
          <EmptyState icon="scan" title={t('library.empty')} text={canWrite ? t('library.emptyHint') : t('library.emptyReadOnly')} />
        ) : null}
        {items.length > 0 ? (
          <div className="toolbar">
            <BodyFilter filter={body} />
          </div>
        ) : null}
        {items.length > 0 && shown.length === 0 ? body.empty : null}
        {shown.length > 0 ? (
          <ul className="img-study-grid" aria-label={t('library.studies')}>
            {shown.map((study) => (
              <li key={study.id}>
                <article
                  className="card img-study-card"
                  aria-current={study.id === selectedId ? 'true' : undefined}
                  onClick={() => selectStudy(study.id)}
                  onDoubleClick={() => navigate(`/imaging/studies/${study.id}`)}
                >
                  <div className="img-study-thumb">
                    {study.thumbnailUrl ? <img src={study.thumbnailUrl} alt="" loading="lazy" decoding="async" /> : null}
                  </div>
                  <div className="img-study-body">
                    <h3>
                      <Link to={`/imaging/studies/${study.id}`} onClick={(e) => e.stopPropagation()}>
                        {study.label}
                      </Link>
                    </h3>
                    <p className="muted small">{study.studyDate ? formatDate(study.studyDate) : t('viewer.noDate')}</p>
                    <div className="row img-study-meta">
                      {study.modalities.map((m) => (
                        <Badge key={m} tone="neutral">
                          {m}
                        </Badge>
                      ))}
                      <span className="tiny muted">
                        {t('library.counts', { series: study.seriesCount, images: study.frameCount })}
                      </span>
                      {study.reportCount > 0 ? <Badge tone="accent">{t('library.reports', { count: study.reportCount })}</Badge> : null}
                      <span className="spacer" />
                      <button
                        type="button"
                        className="text-btn"
                        onClick={(e) => {
                          e.stopPropagation()
                          selectStudy(study.id)
                        }}
                      >
                        {t('library.details')}
                      </button>
                    </div>
                  </div>
                </article>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <ContextPanel
        initiallyOpen={false}
        selectionKey={selected?.id ?? null}
        tabs={[
          {
            id: 'details',
            content: selected ? (
              <StudyDetails key={selected.id} study={selected} canWrite={canWrite} onDeleted={() => setSelectedId(null)} />
            ) : (
              <p className="muted small img-tab">{t('library.selectHint')}</p>
            ),
          },
          ...(selected ? [{ id: 'notes', content: <div className="stack img-tab"><h4>{selected.label}</h4><NotesPanel key={selected.id} targetType="imaging_study" targetId={selected.id} canWrite={canWrite} /></div> }] : []),
        ]}
      />
    </Page>
  )
}
