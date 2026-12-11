/**
 * ECG paper (SVG in paper millimetres): 25 mm/s · 10 mm/mV, 1 mm / 5 mm grid, one band per lead, optional beat
 * markers (signal analysis), comment ranges and a drag selection (time window or point). Peaks survive any zoom
 * level (min/max decimation, `paper.ts`). The SVG's pixel width is `duration × 25 mm/s × zoom`, so an original crop
 * scaled to the same width lines up with it (side-by-side view).
 */
import { useId, useMemo, useRef, useState, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { bands, msToMm, mmToMs, SPEED_MM_S, tracePath } from './paper'
import type { CommentLevel, TraceData } from './studio'

export interface TimeRange {
  fromMs: number
  toMs: number
}

export interface RangeMark extends TimeRange {
  id: string
  lead: string | null
  level: CommentLevel
}

export function traceDuration(data: TraceData): number {
  return data.timeMs.length ? data.timeMs[data.timeMs.length - 1] : 0
}

export function TraceView({
  data,
  label,
  zoom,
  leads,
  beatsByLead,
  marks = [],
  activeMark,
  selection,
  onSelect,
}: {
  data: TraceData
  label: string
  zoom: number
  leads?: string[]
  beatsByLead?: Record<string, number[]>
  marks?: RangeMark[]
  activeMark?: string | null
  selection?: TimeRange | null
  onSelect?: (range: TimeRange | null) => void
}) {
  const { t, i18n } = useTranslation('ecg')
  const uid = useId()
  const names = useMemo(() => leads ?? Object.keys(data.leads), [leads, data])
  const duration = traceDuration(data)
  const widthMm = Math.max(msToMm(duration), 10)
  const layout = useMemo(() => bands(data.leads, names), [data, names])
  const waveformHeight = layout.length ? layout[layout.length - 1].top + layout[layout.length - 1].height : 20
  // The axis is still readable when a long recording is fitted into a small screen width.
  const heightMm = waveformHeight + Math.max(6, 14 / zoom)
  const bucketMs = 1000 / (SPEED_MM_S * zoom)
  const paths = useMemo(
    () => layout.map((band) => ({ band, d: tracePath(data.timeMs, data.leads[band.lead] ?? [], band.zero, bucketMs) })),
    [layout, data, bucketMs],
  )
  const font = Math.max(2.4, 10 / zoom)
  // Keep the ruler readable even at overview zoom and avoid thousands of text elements on a long recording.
  const secondStep = Math.max(1, Math.ceil(45 / (SPEED_MM_S * zoom)), Math.ceil(duration / 1000 / 240))
  const seconds = Array.from({ length: Math.floor(duration / 1000 / secondStep) + 1 }, (_, s) => s * secondStep)
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const [drag, setDrag] = useState<TimeRange | null>(null)
  const start = useRef<{ ms: number; x: number } | null>(null)

  const msAt = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const mm = (event.clientX - box.left) * widthMm / (box.width || Math.round(widthMm * zoom))
    return Math.min(duration, Math.max(0, mmToMs(mm)))
  }
  const down = (event: PointerEvent<SVGSVGElement>) => {
    if (!onSelect || event.button !== 0) return
    event.currentTarget.setPointerCapture?.(event.pointerId)
    const ms = msAt(event)
    start.current = { ms, x: event.clientX }
    setDrag({ fromMs: ms, toMs: ms })
  }
  const move = (event: PointerEvent<SVGSVGElement>) => {
    if (!start.current) return
    const ms = msAt(event)
    setDrag({ fromMs: Math.min(start.current.ms, ms), toMs: Math.max(start.current.ms, ms) })
  }
  const up = (event: PointerEvent<SVGSVGElement>) => {
    if (!start.current || !onSelect) return
    const ms = msAt(event)
    const moved = Math.abs(event.clientX - start.current.x) >= 4
    const a = start.current.ms
    start.current = null
    setDrag(null)
    onSelect(moved ? { fromMs: Math.round(Math.min(a, ms)), toMs: Math.round(Math.max(a, ms)) } : { fromMs: Math.round(a), toMs: Math.round(a) })
  }
  const shown = drag ?? selection ?? null
  const bandOf = (lead: string | null) => layout.find((band) => band.lead === lead)

  return (
    <svg
      className="ecg-paper"
      role="img"
      aria-label={`${t('trace.title')} ${label}`}
      width={Math.round(widthMm * zoom)}
      height={Math.round(heightMm * zoom)}
      viewBox={`0 0 ${widthMm} ${heightMm}`}
      preserveAspectRatio="none"
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={() => { start.current = null; setDrag(null) }}
      data-testid={`ecg-paper-${uid}`}
    >
      <title>{`${t('trace.title')} ${label} · 25 mm/s · 10 mm/mV`}</title>
      <defs>
        <pattern id={`${uid}-minor`} width={1} height={1} patternUnits="userSpaceOnUse"><path className="ecg-grid-minor" d="M1 0H0V1" /></pattern>
        <pattern id={`${uid}-major`} width={5} height={5} patternUnits="userSpaceOnUse"><path className="ecg-grid-major" d="M5 0H0V5" /></pattern>
      </defs>
      <rect className="ecg-paper-bg" x={0} y={0} width={widthMm} height={heightMm} />
      {zoom >= 2 ? <rect width={widthMm} height={waveformHeight} fill={`url(#${uid}-minor)`} /> : null}
      <rect width={widthMm} height={waveformHeight} fill={`url(#${uid}-major)`} />
      {marks.map((mark) => {
        const band = bandOf(mark.lead)
        if (mark.lead && !band) return null // Lead-specific annotations never migrate to another lead.
        const y = band ? band.top : 0
        const h = band ? band.height : waveformHeight
        const x = msToMm(mark.fromMs)
        const w = Math.max(0.5, msToMm(mark.toMs - mark.fromMs))
        return (
          <rect
            key={mark.id}
            className="ecg-range"
            data-level={mark.level}
            aria-current={activeMark === mark.id ? 'true' : undefined}
            x={mark.toMs === mark.fromMs ? x - 0.25 : x}
            y={y}
            width={w}
            height={h}
          />
        )
      })}
      {paths.map(({ band, d }) => (
        <g key={band.lead} data-lead={band.lead}>
          {band.top > 0 ? <line className="ecg-band-divider" x1={0} y1={band.top} x2={widthMm} y2={band.top} /> : null}
          <path className="ecg-ink" d={d} />
          {band.height * zoom >= 14 ? <text className="ecg-lead" x={1} y={band.top + font + 0.5} fontSize={font}>{band.lead}</text> : null}
          {beatsByLead?.[band.lead]?.length ? (
            <path className="ecg-beat" data-lead={band.lead} d={beatsByLead[band.lead].map((ms) => `M${(msToMm(ms) - 0.7).toFixed(2)} ${band.top + 0.3}h1.4l-0.7 1.3z`).join('')} />
          ) : null}
        </g>
      ))}
      {shown ? (
        <rect
          className="ecg-selection"
          x={msToMm(shown.fromMs) - (shown.toMs === shown.fromMs ? 0.25 : 0)}
          y={0}
          width={Math.max(0.5, msToMm(shown.toMs - shown.fromMs))}
          height={waveformHeight}
        />
      ) : null}
      {seconds.map((s) => (
        <text key={s} className="ecg-time" x={Math.min(widthMm - 0.4, msToMm(s * 1000) + 0.4)} textAnchor={msToMm(s * 1000) + 25 / zoom > widthMm && s > 0 ? 'end' : 'start'} y={heightMm - 1.6} fontSize={font}>
          {new Intl.NumberFormat(locale).format(s)} s
        </text>
      ))}
    </svg>
  )
}
