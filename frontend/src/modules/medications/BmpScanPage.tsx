/**
 * Scan a Bundeseinheitlicher Medikationsplan: one DataMatrix per page (camera or photo), the backend parses
 * and combines the pages (ISO-8859-1 XML, KBV Anlage 3), then a capture is reviewed and applied by the human.
 * PZN-only lines get their names from the local PZN cache, from the user, or from a photo of the printed plan.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '@/core/api'
import { formatDate } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, EmptyState, Icon, LoadingLine, Panel, PersonBadge, useToast } from '@/core/ui'
import {
  applyCapture,
  BMP_KIND,
  discardCapture,
  extractPlanPhoto,
  getCapture,
  invalidateMedications,
  medicationKeys,
  mergePhoto,
  parseBmp,
  updateCapturePayload,
  uploadPlanPhoto,
  type BmpCode,
  type BmpParseResult,
} from './api'
import { BmpReviewer } from './BmpReviewer'
import { medicationError } from './parts'
import { BarcodeScanner } from './shared'
import './medications.css'

const POLL_MS = 1500

function PhotoMerge({ personId, bmpCaptureId, onMerged }: { personId: string; bmpCaptureId: string; onMerged: () => void }) {
  const { t } = useTranslation('medications')
  const [photoCaptureId, setPhotoCaptureId] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const merging = useRef(false)
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const { documentId } = await uploadPlanPhoto(file, personId)
      try {
        return (await extractPlanPhoto(documentId)).id
      } catch (error) {
        if (error instanceof ApiError && error.code === 'not_implemented') return null
        throw error
      }
    },
    onMutate: () => setMessage(null),
    onSuccess: (id) => (id ? setPhotoCaptureId(id) : setMessage(t('bmp.photoUnavailable'))),
    onError: (error) => setMessage(medicationError(error, t)),
  })
  const photo = useQuery({
    queryKey: medicationKeys.capture(photoCaptureId ?? ''),
    queryFn: () => getCapture(photoCaptureId!),
    enabled: !!photoCaptureId,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return !status || status === 'pending' || status === 'extracting' ? POLL_MS : false
    },
  })
  useEffect(() => {
    if (photo.data?.status !== 'review' || !photoCaptureId || merging.current) return
    merging.current = true
    mergePhoto(bmpCaptureId, photoCaptureId)
      .then(() => {
        setMessage(t('bmp.photoMerged'))
        setPhotoCaptureId(null)
        onMerged()
      })
      .catch((error: unknown) => setMessage(medicationError(error, t)))
      .finally(() => {
        merging.current = false
      })
  }, [photo.data?.status, photoCaptureId, bmpCaptureId, onMerged, t])

  return (
    <div className="stack med-photo-merge">
      <p className="muted small">{t('bmp.photoHint')}</p>
      <label className="btn small">
        <input
          type="file"
          accept="image/*"
          capture="environment"
          className="sr-only"
          aria-label={t('bmp.photo')}
          onChange={(event) => {
            const file = event.target.files?.[0]
            if (file) upload.mutate(file)
            event.target.value = ''
          }}
        />
        {upload.isPending ? <span className="spinner" aria-hidden="true" /> : <Icon name="image" />}
        {t('bmp.photo')}
      </label>
      {(upload.isPending || (photoCaptureId && photo.data?.status !== 'review')) && <LoadingLine label={t('bmp.photoPending')} />}
      {message && (
        <p className="note-strip info" role="status">
          {message}
        </p>
      )}
    </div>
  )
}

export default function BmpScanPage() {
  const { t } = useTranslation('medications')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const toast = useToast()
  const { person } = useActivePerson()
  const personId = person?.id ?? null
  const [codes, setCodes] = useState<BmpCode[]>([])
  const [result, setResult] = useState<BmpParseResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [captureId, setCaptureId] = useState<string | null>(null)
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null)
  const [scanKey, setScanKey] = useState(0)

  useTheaContext({ module: 'medications', screen: captureId ? 'review' : 'scan', personId, viewText: t('bmp.title') })

  const parse = useMutation({
    mutationFn: (next: BmpCode[]) => parseBmp(next, personId),
    onSuccess: (data, next) => {
      setResult(data)
      setCodes(next)
      setError(null)
    },
    onError: (err) => setError(medicationError(err, t)),
  })

  const capture = useQuery({
    queryKey: medicationKeys.capture(captureId ?? ''),
    queryFn: () => getCapture(captureId!),
    enabled: !!captureId,
  })
  useEffect(() => {
    if (capture.data) setPayload({ ...capture.data.payload })
  }, [capture.data])

  const toReview = useMutation({
    mutationFn: () => parseBmp(codes, personId, true),
    onSuccess: (data) => {
      setResult(data)
      setCaptureId(data.captureId ?? null)
    },
    onError: (err) => setError(medicationError(err, t)),
  })
  const apply = useMutation({
    mutationFn: async () => {
      await updateCapturePayload(captureId!, payload ?? {})
      return applyCapture(captureId!)
    },
    onSuccess: async (applied) => {
      await invalidateMedications(queryClient)
      await queryClient.invalidateQueries({ queryKey: ['capture'] })
      toast(t('bmp.applied', { count: applied.appliedRefs?.length ?? 0 }))
      navigate('/medications')
    },
    onError: (err) => setError(medicationError(err, t)),
  })
  const recheck = useMutation({
    mutationFn: () => updateCapturePayload(captureId!, payload ?? {}),
    onSuccess: (data) => queryClient.setQueryData(medicationKeys.capture(captureId!), data),
    onError: (err) => setError(medicationError(err, t)),
  })

  const restart = () => {
    if (captureId) void discardCapture(captureId).catch(() => undefined)
    setCodes([])
    setResult(null)
    setCaptureId(null)
    setPayload(null)
    setError(null)
    setScanKey((k) => k + 1)
  }

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const plan = result?.plan
  return (
    <Page
      title={t('bmp.title')}
      breadcrumb={<Link to="/medications">{t('nav.title')}</Link>}
      actions={<PersonBadge name={person.displayName} color={person.color} />}
    >
      <div className="med-bmp">
        {!captureId && (
          <Panel title={t('bmp.title')}>
            <div className="stack">
              <p className="small">{t('bmp.intro')}</p>
              <BarcodeScanner
                key={scanKey}
                formats={['data_matrix']}
                onDetect={(raw) => {
                  if (codes.some((c) => c.text === raw)) return
                  parse.mutate([...codes, { text: raw }])
                }}
              />
              {parse.isPending && <LoadingLine label={t('common:state.loading')} />}
            </div>
          </Panel>
        )}
        {error && (
          <p className="note-strip info" role="alert">
            {error}
          </p>
        )}
        {plan && (
          <Panel
            title={plan.author.name ?? t('bmp.title')}
            actions={
              <Button size="small" variant="ghost" onClick={restart}>
                {t('bmp.restart')}
              </Button>
            }
          >
            <div className="stack">
              <p>
                <Badge tone={plan.complete ? 'ok' : 'warn'}>
                  {t('bmp.pages', { scanned: plan.pagesScanned.length, total: plan.pageCount })}
                </Badge>{' '}
                {plan.complete ? (
                  <span className="small">{t('bmp.complete')}</span>
                ) : (
                  <span className="small">{t('bmp.missing', { pages: plan.pagesMissing.join(', ') })}</span>
                )}
              </p>
              <dl className="kv">
                {plan.author.printedAt && (
                  <>
                    <dt>{t('bmp.printedAt')}</dt>
                    <dd>{formatDate(plan.author.printedAt)}</dd>
                  </>
                )}
                <dt>{t('bmp.patient')}</dt>
                <dd>
                  {[plan.patient.givenName, plan.patient.familyName].filter(Boolean).join(' ') || '–'}
                  {result?.patientMatches === true && <span className="muted small"> · {t('bmp.patientMatches')}</span>}
                  {result?.patientMatches === false && (
                    <Badge tone="warn" className="med-patient-warn">
                      {t('bmp.patientOther')}
                    </Badge>
                  )}
                </dd>
              </dl>
              {!captureId && (
                <ul className="med-bmp-preview small">
                  {plan.sections.flatMap((section) =>
                    section.items
                      .filter((item) => item.kind === 'medication')
                      .map((item, index) => (
                        <li key={`${section.title}-${item.page}-${index}`}>
                          <strong>{item.name ?? (item.pzn ? result?.resolvedNames[item.pzn] : null) ?? `PZN ${item.pzn ?? '?'}`}</strong>{' '}
                          <span className="muted">{section.title ?? ''}</span>
                        </li>
                      )),
                  )}
                </ul>
              )}
              {!captureId && (
                <Button variant="primary" disabled={!plan.complete} busy={toReview.isPending} onClick={() => toReview.mutate()}>
                  {t('bmp.review')}
                </Button>
              )}
            </div>
          </Panel>
        )}
        {captureId && capture.data && payload && (
          <Panel title={t('bmp.itemsTitle')}>
            <div className="stack">
              <BmpReviewer captureId={captureId} kind={BMP_KIND} payload={payload} checks={capture.data.checks} onChange={setPayload} />
              <PhotoMerge personId={person.id} bmpCaptureId={captureId} onMerged={() => void capture.refetch()} />
              <div className="row wrap">
                <Button variant="primary" icon="check" busy={apply.isPending} onClick={() => apply.mutate()}>
                  {t('bmp.apply')}
                </Button>
                <Button busy={recheck.isPending} onClick={() => recheck.mutate()}>
                  {t('bmp.recheck')}
                </Button>
                <Button variant="ghost" onClick={restart}>
                  {t('bmp.discard')}
                </Button>
              </div>
            </div>
          </Panel>
        )}
      </div>
    </Page>
  )
}
