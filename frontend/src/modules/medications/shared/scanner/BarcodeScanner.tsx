/**
 * Camera + image upload + manual entry scanner (shared by medications and pharmacy; pharmacy imports this
 * folder, never the other way round). Each distinct code is reported once per mounted scanner via
 * `onDetect(rawValue, format)`; the raw text goes to the backend unchanged.
 *
 * The camera needs a secure context (HTTPS or localhost, plan.md §10). Technical problems are shown as
 * info notes (never alarm colours).
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, Textarea } from '@/core/ui'
import { createDetector, type CodeDetector, type ScanFormat } from './detector'
import './scanner.css'

export interface BarcodeScannerProps {
  formats: ScanFormat[]
  onDetect: (rawValue: string, format: string) => void
  /** Start the camera right away (quick capture). Default: start on click. */
  autoStart?: boolean
  /** Report the same code again after this many ms (default: never within one mount). */
  repeatAfterMs?: number
  hint?: ReactNode
  /** Show a text field to paste or type a code (accessibility, scanners in keyboard mode). */
  allowManual?: boolean
  /** Injected in tests. */
  detectorFactory?: (formats: ScanFormat[]) => Promise<CodeDetector>
}

type CameraState = 'idle' | 'starting' | 'running' | 'error'
type ScanProblem = 'insecure' | 'unsupported' | 'denied' | 'camera' | 'library' | 'nothing_found' | null

const SCAN_INTERVAL_MS = 300

export function BarcodeScanner({
  formats,
  onDetect,
  autoStart = false,
  repeatAfterMs,
  hint,
  allowManual = true,
  detectorFactory = createDetector,
}: BarcodeScannerProps) {
  const { t } = useTranslation('medications')
  const video = useRef<HTMLVideoElement>(null)
  const stream = useRef<MediaStream | null>(null)
  const cameraRequest = useRef(0)
  const timer = useRef<number | null>(null)
  const detector = useRef<CodeDetector | null>(null)
  const seen = useRef(new Map<string, number>())
  const onDetectRef = useRef(onDetect)
  const [camera, setCamera] = useState<CameraState>('idle')
  const [problem, setProblem] = useState<ScanProblem>(null)
  const [manual, setManual] = useState('')
  const [busy, setBusy] = useState(false)
  const formatsKey = formats.join(',')

  useEffect(() => {
    onDetectRef.current = onDetect
  }, [onDetect])

  const report = useCallback(
    (value: string, format: string) => {
      const now = Date.now()
      const last = seen.current.get(value)
      if (last !== undefined && (repeatAfterMs === undefined || now - last < repeatAfterMs)) return false
      seen.current.set(value, now)
      onDetectRef.current(value, format)
      return true
    },
    [repeatAfterMs],
  )

  const getDetector = useCallback(async () => {
    if (!detector.current) detector.current = await detectorFactory(formatsKey.split(',') as ScanFormat[])
    return detector.current
  }, [detectorFactory, formatsKey])

  const stop = useCallback(() => {
    cameraRequest.current += 1
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = null
    stream.current?.getTracks().forEach((track) => track.stop())
    stream.current = null
    if (video.current) video.current.srcObject = null
    setCamera((state) => (state === 'error' ? state : 'idle'))
  }, [])

  const loop = useCallback(async (request: number) => {
    const element = video.current
    if (!element || !stream.current || request !== cameraRequest.current) return
    try {
      if (element.readyState >= 2) {
        const found = await (await getDetector()).detect(element)
        if (request !== cameraRequest.current) return
        for (const code of found) report(code.rawValue, code.format)
      }
    } catch {
      /* a single frame failing is harmless */
    }
    if (stream.current && request === cameraRequest.current) {
      timer.current = window.setTimeout(() => void loop(request), SCAN_INTERVAL_MS)
    }
  }, [getDetector, report])

  const start = useCallback(async () => {
    const request = ++cameraRequest.current
    setProblem(null)
    if (typeof window !== 'undefined' && window.isSecureContext === false) {
      setProblem('insecure')
      setCamera('error')
      return
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setProblem('unsupported')
      setCamera('error')
      return
    }
    setCamera('starting')
    try {
      await getDetector()
    } catch {
      if (request === cameraRequest.current) {
        setProblem('library')
        setCamera('error')
      }
      return
    }
    if (request !== cameraRequest.current) return
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
        audio: false,
      })
      if (request !== cameraRequest.current) {
        media.getTracks().forEach((track) => track.stop())
        return
      }
      stream.current = media
      if (video.current) {
        video.current.srcObject = media
        await video.current.play().catch(() => undefined)
      }
      if (request !== cameraRequest.current) return
      setCamera('running')
      void loop(request)
    } catch (error) {
      if (request !== cameraRequest.current) return
      setProblem(error instanceof DOMException && error.name === 'NotAllowedError' ? 'denied' : 'camera')
      setCamera('error')
    }
  }, [getDetector, loop])

  useEffect(() => {
    if (autoStart) void start()
    return () => stop()
  }, [autoStart, start, stop])

  const scanFile = async (file: File) => {
    setProblem(null)
    setBusy(true)
    try {
      const found = await (await getDetector()).detect(file)
      const fresh = found.filter((code) => report(code.rawValue, code.format))
      if (found.length === 0) setProblem('nothing_found')
      else if (fresh.length === 0) setProblem(null)
    } catch {
      setProblem('library')
    } finally {
      setBusy(false)
    }
  }

  const submitManual = () => {
    const value = manual.trim()
    if (!value) return
    seen.current.delete(value)
    report(value, 'manual')
    setManual('')
  }

  return (
    <div className="med-scan">
      <div className="med-scan-stage" data-state={camera}>
        <video ref={video} className="med-scan-video" muted playsInline aria-label={t('scanner.video')} />
        {camera !== 'running' && (
          <div className="med-scan-placeholder">
            <p className="muted small">{hint ?? t('scanner.hint')}</p>
            <Button variant="primary" icon="scan" busy={camera === 'starting'} onClick={() => void start()}>
              {t('scanner.start')}
            </Button>
          </div>
        )}
        {camera === 'running' && <div className="med-scan-frame" aria-hidden="true" />}
      </div>
      <div className="row med-scan-actions">
        {camera === 'running' && (
          <Button size="small" icon="x" onClick={stop}>
            {t('scanner.stop')}
          </Button>
        )}
        <label className="btn small">
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void scanFile(file)
              event.target.value = ''
            }}
          />
          {busy ? <span className="spinner" aria-hidden="true" /> : null}
          {t('scanner.upload')}
        </label>
      </div>
      {problem && (
        <p className="note-strip info" role="status">
          {t(`scanner.problem.${problem}`)}
        </p>
      )}
      {allowManual && (
        <details className="med-scan-manual">
          <summary>{t('scanner.manual')}</summary>
          <Textarea
            aria-label={t('scanner.manualLabel')}
            rows={3}
            value={manual}
            onChange={(event) => setManual(event.target.value)}
            placeholder={t('scanner.manualPlaceholder')}
          />
          <Button size="small" onClick={submitManual} disabled={!manual.trim()}>
            {t('scanner.manualSubmit')}
          </Button>
        </details>
      )}
    </div>
  )
}
