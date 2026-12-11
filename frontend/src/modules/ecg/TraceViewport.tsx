/** Scrollable ECG paper with a visible time-window navigator and synchronized original if available. */
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/core/ui'
import { formatSeconds, mmToMs, msToMm } from './paper'
import { traceOriginalUrl, type Trace } from './studio'

export function TraceViewport({ trace, children, duration, zoom, layout, hasOriginal, focusAt, onFit }: {
  trace: Trace
  children: ReactNode
  duration: number
  zoom: number
  layout: 'stacked' | 'columns'
  hasOriginal: boolean
  focusAt: number | null
  onFit: (zoom: number) => void
}) {
  const { t, i18n } = useTranslation('ecg')
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const primary = useRef<HTMLDivElement>(null)
  const mirror = useRef<HTMLDivElement>(null)
  const timeStart = useRef(0)
  const lastFocus = useRef<number | null>(null)
  const [viewport, setViewport] = useState({ from: 0, to: duration, width: 0 })
  const widthMm = Math.max(msToMm(duration), 10)
  const width = Math.round(widthMm * zoom)
  const update = (node: HTMLDivElement) => {
    const from = Math.min(duration, mmToMs(node.scrollLeft / zoom))
    const to = Math.min(duration, mmToMs((node.scrollLeft + node.clientWidth) / zoom))
    timeStart.current = from
    setViewport({ from, to, width: node.clientWidth })
  }
  const scrollTo = (ms: number) => {
    const node = primary.current
    if (!node) return
    const left = Math.max(0, Math.min(msToMm(ms) * zoom, Math.max(0, node.scrollWidth - node.clientWidth)))
    node.scrollLeft = left
    if (mirror.current) mirror.current.scrollLeft = left
    update(node)
  }
  const onScroll = (node: HTMLDivElement, other: HTMLDivElement | null) => {
    // Both panes share a horizontal scale. A write triggers one scroll event on the other pane;
    // guard the equal position so that there is no feedback loop.
    if (other && Math.abs(other.scrollLeft - node.scrollLeft) > 1) other.scrollLeft = node.scrollLeft
    update(node)
  }
  useLayoutEffect(() => {
    const node = primary.current
    if (!node) return
    const measure = () => update(node)
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    if (focusAt !== null && focusAt !== lastFocus.current) {
      scrollTo(focusAt - mmToMs(node.clientWidth / zoom) / 4)
    } else {
      // Changing zoom / layout preserves the time at the left edge, not the old pixel offset.
      scrollTo(timeStart.current)
    }
    lastFocus.current = focusAt
    return () => observer.disconnect()
  }, [zoom, width, layout, hasOriginal, focusAt])

  const original = hasOriginal ? <figure className="ecg-figure">
    <figcaption className="eyebrow">{t('sideBySide.original')}</figcaption>
    <img className="ecg-original" src={traceOriginalUrl(trace.id)} alt={t('sideBySide.original')} style={{ width }} />
  </figure> : null
  const reconstructed = hasOriginal ? <figure className="ecg-figure">
    <figcaption className="eyebrow">{t(trace.reconstructed ? 'sideBySide.reconstructed' : 'sideBySide.vector')}</figcaption>
    {children}
  </figure> : children
  const visibleMs = viewport.width > 0 ? Math.min(duration, mmToMs(viewport.width / zoom)) : duration
  const maxStart = Math.max(0, duration - visibleMs)
  const from = Math.min(maxStart, viewport.from)
  const to = Math.min(duration, from + visibleMs)
  const hasOverflow = viewport.width > 0 && width > viewport.width

  return (
    <div className="stack ecg-trace-viewport">
      <div className="row wrap ecg-viewport-tools">
        <span className="small muted">{t('traces.visibleWindow', { from: formatSeconds(from, locale), to: formatSeconds(to, locale), duration: formatSeconds(duration, locale) })}</span>
        <span className="spacer" />
        <Button size="small" variant="ghost" disabled={!viewport.width} onClick={() => onFit(Math.max(0.35, Math.min(12, (viewport.width - 1) / widthMm)))}>{t('traces.fitWidth')}</Button>
      </div>
      {hasOverflow && maxStart >= 1 ? <div className="row ecg-time-navigator">
        <Button size="small" variant="ghost" icon="chevron-left" aria-label={t('traces.previousWindow')} title={t('traces.previousWindow')} disabled={from < 1} onClick={() => scrollTo(from - visibleMs * 0.8)} />
        <input type="range" min={0} max={Math.max(1, maxStart)} step="any" value={from} aria-label={t('traces.timeNavigator')} aria-valuetext={`${formatSeconds(from, locale)} – ${formatSeconds(to, locale)}`} onChange={(e) => scrollTo(Number(e.target.value))} />
        <Button size="small" variant="ghost" icon="chevron-right" aria-label={t('traces.nextWindow')} title={t('traces.nextWindow')} disabled={maxStart - from < 1} onClick={() => scrollTo(from + visibleMs * 0.8)} />
      </div> : null}
      {hasOriginal && layout === 'columns' ? <div className="ecg-columns" data-testid="ecg-sbs">
        <div className="ecg-scroll" ref={mirror} onScroll={(e) => onScroll(e.currentTarget, primary.current)}><div style={{ width }}>{original}</div></div>
        <div className="ecg-scroll" ref={primary} onScroll={(e) => onScroll(e.currentTarget, mirror.current)}><div style={{ width }}>{reconstructed}</div></div>
      </div> : <div className="ecg-scroll" ref={primary} onScroll={(e) => onScroll(e.currentTarget, null)} data-testid={hasOriginal ? 'ecg-sbs' : undefined}>
        {hasOriginal ? <div className="ecg-stack" style={{ width }}>{original}{reconstructed}</div> : reconstructed}
      </div>}
    </div>
  )
}
