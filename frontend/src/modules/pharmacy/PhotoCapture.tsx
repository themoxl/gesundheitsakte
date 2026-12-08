/**
 * Secondary scan path "Foto der Packung": upload the photo as a document of the active person
 * A photo can supply only the expiry of a package already being entered, or create a separate package.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useEgressPreview } from '@/core/ai'
import { ApiError } from '@/core/api'
import { extractionPreview, startExtraction } from '@/core/capture/api'
import { Button, Icon, LoadingLine, Panel, useToast } from '@/core/ui'
import { formatExpiry } from '@/modules/medications/shared'
import {
  applyCapture,
  discardCapture,
  getCapture,
  invalidateAfterChange,
  pharmacyKeys,
  PHOTO_CAPTURE_KIND,
  type ExpiryPrecision,
  updateCapturePayload,
  uploadPhoto,
} from './api'
import { PackagePhotoReviewer } from './PackagePhotoReviewer'
import { pharmacyError } from './shared'

const POLL_MS = 1500

type Phase =
  | { kind: 'idle' }
  | { kind: 'unavailable'; documentId: string }
  | { kind: 'capture'; documentId: string; captureId: string }

interface PhotoExpiry {
  expiry: string
  precision: ExpiryPrecision
}

export function PhotoCapture({ personId, onExpiry, onWorkingChange }: {
  personId: string | null
  onExpiry?: (value: PhotoExpiry) => void
  onWorkingChange?: (working: boolean) => void
}) {
  const { t } = useTranslation('pharmacy')
  const queryClient = useQueryClient()
  const toast = useToast()
  const egress = useEgressPreview()
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const { document } = await uploadPhoto(file, personId!)
      const body = { documentId: document.id, kind: PHOTO_CAPTURE_KIND }
      for (let attempt = 0; ; attempt += 1) {
        try {
          const capture = await startExtraction(body)
          return { documentId: document.id, captureId: capture.id }
        } catch (error) {
          if (!(error instanceof ApiError)) throw error
          if (error.code === 'not_implemented') return { documentId: document.id, captureId: null }
          if (error.code === 'preview_required') {
            const preview = await egress.confirm(async () => (await extractionPreview(body)).preview, { always: true })
            if (!preview) return null
            const capture = await startExtraction({ ...body, previewId: preview.id, previewSha256: preview.sha256 })
            return { documentId: document.id, captureId: capture.id }
          }
          if (error.code !== 'document_not_ready' || attempt >= 19) throw error
          await new Promise((resolve) => setTimeout(resolve, POLL_MS))
        }
      }
    },
    onMutate: () => {
      setProblem(null)
      setPayload(null)
      setPhase({ kind: 'idle' })
    },
    onSuccess: (value) => {
      if (!value) return
      const { documentId, captureId } = value
      setPhase(captureId ? { kind: 'capture', documentId, captureId } : { kind: 'unavailable', documentId })
    },
    onError: (error) => setProblem(pharmacyError(error, t)),
  })

  const captureId = phase.kind === 'capture' ? phase.captureId : null
  const capture = useQuery({
    queryKey: pharmacyKeys.capture(captureId ?? ''),
    queryFn: () => getCapture(captureId!),
    enabled: captureId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return !status || status === 'pending' || status === 'extracting' ? POLL_MS : false
    },
  })
  const status = capture.data?.status
  const working = upload.isPending || phase.kind === 'capture'

  useEffect(() => onWorkingChange?.(working), [onWorkingChange, working])

  useEffect(() => {
    if (status === 'review' && capture.data && payload === null) setPayload({ ...capture.data.payload })
  }, [status, capture.data, payload])

  const reset = () => {
    setPhase({ kind: 'idle' })
    setPayload(null)
    setProblem(null)
  }

  const apply = useMutation({
    mutationFn: async (date?: PhotoExpiry) => {
      if (date) {
        await discardCapture(captureId!)
        return date
      }
      await updateCapturePayload(captureId!, payload ?? {})
      await applyCapture(captureId!)
      return null
    },
    onSuccess: async (date) => {
      await queryClient.invalidateQueries({ queryKey: ['capture'] })
      if (date) {
        onExpiry?.(date)
      } else {
        await invalidateAfterChange(queryClient)
        toast(t('photo.applied'))
      }
      reset()
    },
    onError: (error) => setProblem(pharmacyError(error, t)),
  })

  const discard = useMutation({
    mutationFn: () => discardCapture(captureId!),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['capture'] })
      reset()
    },
    onError: (error) => setProblem(pharmacyError(error, t)),
  })

  const photoExpiry: PhotoExpiry | undefined =
    typeof payload?.expiry === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(payload.expiry)
      ? { expiry: payload.expiry, precision: payload.expiry_precision === 'day' ? 'day' : 'month' }
      : undefined
  const buttonLabel = t(onExpiry ? 'photo.expiryChoose' : 'photo.choose')
  const content = (
      <div className="stack">
        {egress.dialog}
        {!onExpiry && <p className="muted small">{t('photo.hint')}</p>}
        {personId ? (
          <div className="row wrap">
            <label className="btn" aria-disabled={working || undefined}>
              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="sr-only"
                disabled={working}
                aria-label={buttonLabel}
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  if (file) upload.mutate(file)
                  event.target.value = ''
                }}
              />
              {upload.isPending ? <span className="spinner" aria-hidden="true" /> : <Icon name="image" />}
              {buttonLabel}
            </label>
          </div>
        ) : (
          <p className="muted small">{t('photo.needsPerson')}</p>
        )}
        {upload.isPending && <LoadingLine label={t('photo.uploading')} />}
        {phase.kind === 'unavailable' && (
          <div className="note-strip info" role="status">
            <Icon name="info" />
            <p>
              {t('photo.notAvailable')} <Link to={`/documents/${phase.documentId}`}>{t('photo.openDocument')}</Link>
            </p>
          </div>
        )}
        {phase.kind === 'capture' && (status === undefined || status === 'pending' || status === 'extracting') && !capture.error && (
          <LoadingLine label={t('photo.extracting')} />
        )}
        {phase.kind === 'capture' && (status === 'error' || capture.error) && (
          <div className="note-strip info" role="status">
            <Icon name="info" />
            <p>
              {t('photo.failed')} <Link to={`/documents/${phase.documentId}`}>{t('photo.openDocument')}</Link>
            </p>
          </div>
        )}
        {phase.kind === 'capture' && status === 'review' && capture.data && payload && (
          <div className="stack pha-photo-review">
            {onExpiry ? (
              <div className="note-strip ki">
                <Icon name="sparkle" />
                <p>
                  {photoExpiry
                    ? t('photo.expirySuggestion', { date: formatExpiry(photoExpiry.expiry, photoExpiry.precision) })
                    : t('photo.expiryUnreadable')}
                  {typeof payload.expiry_text === 'string' && <> <span className="mono">{payload.expiry_text}</span></>}
                </p>
              </div>
            ) : (
              <PackagePhotoReviewer
                captureId={capture.data.id}
                kind={PHOTO_CAPTURE_KIND}
                payload={payload}
                checks={capture.data.checks}
                onChange={setPayload}
              />
            )}
            <div className="row wrap">
              <Button
                variant={onExpiry ? 'default' : 'primary'}
                icon="check"
                busy={apply.isPending}
                disabled={discard.isPending || (!!onExpiry && !photoExpiry)}
                onClick={() => apply.mutate(onExpiry ? photoExpiry : undefined)}
              >
                {t(onExpiry ? 'photo.expiryApply' : 'photo.apply')}
              </Button>
              <Button variant="ghost" busy={discard.isPending} disabled={apply.isPending} onClick={() => discard.mutate()}>
                {t('photo.discard')}
              </Button>
            </div>
          </div>
        )}
        {captureId && status !== 'review' && (
          <div className="row">
            <Button variant="ghost" busy={discard.isPending} onClick={() => discard.mutate()}>
              {t('photo.discard')}
            </Button>
          </div>
        )}
        {problem && (
          <div className="note-strip info" role="status">
            <Icon name="info" />
            <p>{problem}</p>
          </div>
        )}
      </div>
  )

  return onExpiry ? <div className="pha-photo pha-expiry-photo">{content}</div> : (
    <Panel title={t('photo.title')} className="pha-photo">
      {content}
    </Panel>
  )
}
