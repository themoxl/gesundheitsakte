/**
 * Left side of the hearing page: the photo or PDF of the printout, zoomable, a strip of thumbnails when there are
 * several, "Foto hinzufügen" (upload) or "Aus der Akte" (a photo filed under Dokumente before, `RecordPick`) and
 * "Werte aus diesem Foto lesen" for the photo shown. Reading runs in the background;
 * the photo shows a calm progress line meanwhile. PDF pages are shown as the server's page images, so photos and
 * PDFs zoom the same way (and pdf.js is not needed here).
 */
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { ACCEPT, isProcessing, pageImageUrl, thumbUrl, useDocument } from '@/core/documents/api'
import { Badge, Button, EmptyState, FileDrop, Icon, IconButton, LoadingLine } from '@/core/ui'
import type { Procedure } from '../api'
import type { HearingReading, PhotoReading } from './useHearingReading'
import { RecordPick, useRecordPick } from './RecordPick'
import { useReportUploads } from './useReportUploads'
import './hearing-photos.css'

const browserImages = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif'])
const ZOOM_MIN = 0.5
const ZOOM_MAX = 4
/** Pages of a PDF shown at most (a printout has one or two). */
const MAX_PAGES = 12
/** Page images are rendered sharp enough for zooming in on the numbers. */
const PAGE_DPI = 200

interface HearingPhotosProps {
  procedure: Procedure
  canWrite: boolean
  selectedId?: string
  onSelect: (id: string) => void
  reading: HearingReading
  /** "Werte aus diesem Foto lesen" is the main next step (no values and no suggestion yet). */
  readIsPrimary: boolean
  /** Show the values side (phone: switches the view). */
  onShowValues: () => void
}

export function HearingPhotos({ procedure, canWrite, selectedId, onSelect, reading, readIsPrimary, onShowValues }: HearingPhotosProps) {
  const { t } = useTranslation('procedures')
  const reports = procedure.reports
  const selected = reports.find((report) => report.id === selectedId) ?? reports[0]
  const [zooms, setZooms] = useState<Record<string, number>>({})
  const uploads = useReportUploads()
  const picker = useRef<HTMLInputElement>(null)
  const pick = useRecordPick(procedure.personId)
  const [fromRecord, setFromRecord] = useState(false)
  const add = useMutation({
    mutationFn: ({ files = [], existing = [] }: { files?: File[]; existing?: string[] }) =>
      uploads.uploadAndLink(procedure, files, procedure.performedOn, existing),
    onSuccess: (ids) => {
      setFromRecord(false)
      const fresh = ids.find((id) => !reports.some((report) => report.id === id)) ?? ids[0]
      if (fresh) onSelect(fresh)
    },
  })
  const adding = add.isPending || uploads.busy
  const takeOver = pick.pickedFiles.length > 0 && (
    <div className="row wrap">
      <Button variant="primary" icon="link" busy={add.isPending} onClick={() => add.mutate({ existing: pick.pickedFiles.map((file) => file.id) })}>
        {t('hearing.photos.takeOver', { count: pick.pickedFiles.length })}
      </Button>
    </div>
  )
  const openRecord = () => {
    if (pick.suggested.length === 0) pick.setShowOthers(true)
    setFromRecord(true)
  }
  const filePicker = (
    <input
      ref={picker}
      type="file"
      hidden
      multiple
      accept={ACCEPT}
      onChange={(event) => {
        const files = Array.from(event.target.files ?? [])
        event.target.value = ''
        if (files.length > 0) add.mutate({ files })
      }}
    />
  )

  if (!selected) {
    return (
      <div className="stack proc-hearing-photos">
        {canWrite ? (
          <>
            <RecordPick pick={pick} disabled={adding} />
            {takeOver}
            <FileDrop
              accept={ACCEPT}
              disabled={adding}
              label={t('hearing.photos.dropTitle')}
              hint={t('hearing.photos.dropHint')}
              onFiles={(files) => add.mutate({ files })}
            />
            {adding && <LoadingLine label={t('hearing.photos.uploading')} />}
            {add.isError && <p className="field-error" role="alert">{errorMessage(add.error, t)}</p>}
          </>
        ) : (
          <EmptyState compact icon="image" title={t('hearing.photos.none')} />
        )}
      </div>
    )
  }

  const number = reports.indexOf(selected) + 1
  return (
    <div className="stack proc-hearing-photos">
      {filePicker}
      {reports.length > 1 && (
        <div className="proc-hearing-thumbs" role="group" aria-label={t('hearing.photos.all')}>
          {reports.map((report, index) => (
            <Thumb
              key={report.id}
              id={report.id}
              label={t('hearing.photos.number', { n: index + 1 })}
              title={report.label}
              selected={report.id === selected.id}
              reading={reading.photos.get(report.id)}
              onSelect={() => onSelect(report.id)}
            />
          ))}
        </div>
      )}
      {fromRecord && (
        <div className="stack proc-hearing-record" role="group" aria-label={t('hearing.photos.fromRecord')}>
          <RecordPick pick={pick} disabled={adding} />
          <div className="row wrap">
            {takeOver}
            <Button variant="ghost" disabled={add.isPending} onClick={() => setFromRecord(false)}>{t('common:actions.cancel')}</Button>
          </div>
        </div>
      )}
      <PhotoView
        key={selected.id}
        documentId={selected.id}
        number={number}
        canWrite={canWrite}
        zoom={zooms[selected.id] ?? 1}
        onZoom={(zoom) => setZooms((current) => ({ ...current, [selected.id]: zoom }))}
        reading={reading}
        readIsPrimary={readIsPrimary}
        onShowValues={onShowValues}
        adding={adding}
        onAdd={() => picker.current?.click()}
        onFromRecord={pick.any && !fromRecord ? openRecord : undefined}
      />
      {add.isError && <p className="field-error" role="alert">{errorMessage(add.error, t)}</p>}
    </div>
  )
}

function Thumb({ id, label, title, selected, reading, onSelect }: {
  id: string
  label: string
  title: string
  selected: boolean
  reading?: PhotoReading
  onSelect: () => void
}) {
  const { t } = useTranslation('procedures')
  const [failed, setFailed] = useState(false)
  return (
    <button type="button" className="proc-hearing-thumb" aria-pressed={selected} title={title || label} onClick={onSelect}>
      <span className="proc-hearing-thumb-img">
        {failed ? <Icon name="image" /> : <img src={thumbUrl(id, 1, 96)} alt="" loading="lazy" onError={() => setFailed(true)} />}
        {(reading?.state === 'reading' || reading?.state === 'starting') && (
          <span className="proc-hearing-thumb-state"><span className="spinner" aria-hidden="true" /></span>
        )}
      </span>
      <span className="proc-hearing-thumb-label">
        {label}
        {reading?.state === 'reading' && <span className="sr-only"> · {t('hearing.read.reading')}</span>}
        {reading?.state === 'ready' && <Badge tone="ki">{t('hearing.read.readyBadge')}</Badge>}
        {reading?.state === 'error' && <Icon name="info" aria-label={t('hearing.read.failedShort')} />}
      </span>
    </button>
  )
}

function PhotoView({ documentId, number, canWrite, zoom, onZoom, reading, readIsPrimary, onShowValues, adding, onAdd, onFromRecord }: {
  documentId: string
  number: number
  canWrite: boolean
  zoom: number
  onZoom: (zoom: number) => void
  reading: HearingReading
  readIsPrimary: boolean
  onShowValues: () => void
  adding: boolean
  onAdd: () => void
  /** "Aus der Akte": link a photo filed under Dokumente before (only while there is one to offer). */
  onFromRecord?: () => void
}) {
  const { t } = useTranslation('procedures')
  const query = useDocument(documentId)
  const document = query.data
  const [imageFailed, setImageFailed] = useState(false)
  const isPdf = document?.mime === 'application/pdf'
  const imageUrl = !document || imageFailed
    ? null
    : browserImages.has(document.mime)
      ? document.fileUrl
      : document.mime.startsWith('image/') && !isProcessing(document) ? pageImageUrl(document.id, 1) : null
  const viewable = (isPdf && !imageFailed) || imageUrl !== null
  const state = reading.photos.get(documentId)
  // "starting" covers the egress preview dialog: the button waits, but nothing is being read yet.
  const busy = state?.state === 'reading' || state?.state === 'starting'
  const readingNow = state?.state === 'reading'
  const preparing = document ? isProcessing(document) : true
  const zoomBy = (step: number) => onZoom(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round((zoom + step) * 100) / 100)))

  let readControl = null
  if (canWrite) {
    if (reading.aiReady === false) {
      readControl = (
        <p className="tiny muted proc-hearing-noai">
          {t('hearing.read.noAi')} <Link to="/settings?tab=module-ai">{t('hearing.read.noAiLink')}</Link>
        </p>
      )
    } else if (state?.state === 'ready') {
      readControl = (
        <span className="row proc-hearing-ready">
          <Badge tone="ki">{t('hearing.read.ready')}</Badge>
          <Button size="small" variant="ghost" className="proc-hearing-show-values" onClick={onShowValues}>{t('hearing.read.check')}</Button>
        </span>
      )
    } else {
      readControl = (
        <Button
          size="small"
          variant={readIsPrimary && !busy ? 'primary' : 'default'}
          icon="sparkle"
          busy={busy || (preparing && query.isSuccess)}
          disabled={reading.aiReady === undefined || !document || preparing}
          onClick={() => reading.read(documentId)}
        >
          {busy
            ? t('hearing.read.reading')
            : preparing && query.isSuccess
              ? t('hearing.read.preparing')
              : state?.state === 'error' ? t('hearing.read.again') : t('hearing.read.button')}
        </Button>
      )
    }
  }

  return (
    <div className="stack proc-hearing-photo">
      {readControl && <div className="row wrap proc-hearing-photo-actions">{readControl}</div>}
      <div className="row wrap proc-hearing-photo-bar">
        {viewable && (
          <span className="row proc-hearing-zoom">
            <IconButton icon="zoom-out" label={t('hearing.original.zoomOut')} disabled={zoom <= ZOOM_MIN} onClick={() => zoomBy(-0.25)} />
            <button type="button" className="text-btn small proc-hearing-zoom-value" title={t('hearing.photos.fit')} onClick={() => onZoom(1)}>
              {Math.round(zoom * 100)} %
            </button>
            <IconButton icon="zoom-in" label={t('hearing.original.zoomIn')} disabled={zoom >= ZOOM_MAX} onClick={() => zoomBy(0.25)} />
          </span>
        )}
        <Link className="icon-btn" to={`/documents/${documentId}`} aria-label={t('hearing.original.open')} title={t('hearing.original.open')}>
          <Icon name="external" />
        </Link>
        <span className="spacer" />
        {canWrite && onFromRecord && (
          <Button size="small" variant="ghost" icon="folder" disabled={adding} onClick={onFromRecord}>
            {t('hearing.photos.fromRecord')}
          </Button>
        )}
        {canWrite && (
          <Button size="small" variant="ghost" icon="plus" busy={adding} onClick={onAdd}>
            {t('hearing.photos.add')}
          </Button>
        )}
      </div>
      {readingNow && (
        <p className="note-strip info proc-hearing-photo-status" role="status">
          <span className="spinner" aria-hidden="true" />
          <span className="small">{t('hearing.read.readingNote', { n: number })}</span>
        </p>
      )}
      {state?.state === 'error' && (
        <p className="note-strip info proc-hearing-photo-status" role="alert">
          <Icon name="info" />
          <span className="small">{t('hearing.read.failed', { message: state.message })}</span>
        </p>
      )}
      <div
        className="proc-hearing-viewport"
        tabIndex={0}
        role="region"
        aria-label={t('hearing.photos.region', { n: number })}
        data-busy={readingNow || undefined}
      >
        {query.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : query.isError ? (
          <EmptyState compact error icon="alert" title={t('hearing.original.previewUnavailable')} text={errorMessage(query.error, t)} />
        ) : isPdf && document && !imageFailed ? (
          <div className="proc-hearing-pages">
            {Array.from({ length: Math.min(MAX_PAGES, Math.max(1, document.pageCount ?? 1)) }, (_, index) => (
              <img
                key={index}
                className="proc-hearing-image proc-hearing-page"
                src={pageImageUrl(document.id, index + 1, PAGE_DPI)}
                style={{ width: `${zoom * 100}%` }}
                alt={t('hearing.photos.page', { title: document.title || document.originalFilename, page: index + 1 })}
                loading={index === 0 ? 'eager' : 'lazy'}
                onError={() => setImageFailed(true)}
              />
            ))}
          </div>
        ) : imageUrl && document ? (
          <img
            className="proc-hearing-image"
            src={imageUrl}
            style={{ width: `${zoom * 100}%` }}
            alt={document.title || document.originalFilename}
            onError={() => setImageFailed(true)}
          />
        ) : preparing ? (
          <LoadingLine label={t('hearing.read.preparing')} />
        ) : (
          <EmptyState compact icon="document" title={t('hearing.original.previewUnavailable')} />
        )}
      </div>
    </div>
  )
}
