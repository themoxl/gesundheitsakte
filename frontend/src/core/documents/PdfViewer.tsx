/**
 * pdf.js viewer: renders every page to a canvas on `.paper` inside `.doc-stage`. Loaded lazily via React.lazy
 * (default export) so pdfjs-dist never loads in tests or on pages that do not show PDFs.
 * pdf.js v6 no longer evaluates code (`isEvalSupported` was removed); the worker is served from our origin
 * (CSP worker-src 'self').
 * Legacy build on purpose: the modern build needs very new JS (Map.getOrInsert, Math.sumPrecise,
 * Uint8Array.toHex, Float16Array) and fails in older browsers and Android WebViews (e.g. Chrome 133).
 */
import * as pdfjs from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState, LoadingLine } from '@/core/ui'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

type PdfDocument = Awaited<ReturnType<typeof pdfjs.getDocument>['promise']>

export interface PdfViewerProps {
  url: string
  /** Page to scroll to (1-based) */
  page?: number
  zoom?: number
  onPageCount?: (count: number) => void
}

function PdfPage({ doc, pageNo, zoom }: { doc: PdfDocument; pageNo: number; zoom: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  useEffect(() => {
    let cancelled = false
    let task: ReturnType<Awaited<ReturnType<PdfDocument['getPage']>>['render']> | null = null
    void doc.getPage(pageNo).then((page) => {
      if (cancelled || !canvas.current) return
      const ratio = window.devicePixelRatio || 1
      const viewport = page.getViewport({ scale: zoom * ratio })
      const element = canvas.current
      element.width = Math.floor(viewport.width)
      element.height = Math.floor(viewport.height)
      setSize({ width: viewport.width / ratio, height: viewport.height / ratio })
      task = page.render({ canvas: element, viewport })
      task.promise.catch(() => {
        /* cancelled */
      })
    })
    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [doc, pageNo, zoom])
  return (
    <div className="paper" id={`pdf-page-${pageNo}`} data-page={pageNo} style={size ? { width: size.width } : undefined}>
      <canvas ref={canvas} aria-label={`Seite ${pageNo}`} />
    </div>
  )
}

export default function PdfViewer({ url, page, zoom = 1.4, onPageCount }: PdfViewerProps) {
  const { t } = useTranslation('documents')
  const [doc, setDoc] = useState<PdfDocument | null>(null)
  const [failed, setFailed] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const pageCountCallback = useRef(onPageCount)
  pageCountCallback.current = onPageCount

  useEffect(() => {
    setDoc(null)
    setFailed(false)
    const task = pdfjs.getDocument({ url, withCredentials: true })
    task.promise.then(
      (loaded) => {
        setDoc(loaded)
        pageCountCallback.current?.(loaded.numPages)
      },
      () => setFailed(true),
    )
    return () => {
      void task.destroy()
    }
  }, [url])

  useEffect(() => {
    if (!page || !doc) return
    stage.current?.querySelector(`#pdf-page-${page}`)?.scrollIntoView({ block: 'start' })
  }, [page, doc])

  if (failed) return <EmptyState error icon="alert" title={t('viewer.failed')} />
  if (!doc) return <LoadingLine label={t('viewer.loading')} />
  return (
    <div className="doc-stage" ref={stage}>
      {Array.from({ length: doc.numPages }, (_, i) => (
        <PdfPage key={i + 1} doc={doc} pageNo={i + 1} zoom={zoom} />
      ))}
    </div>
  )
}
