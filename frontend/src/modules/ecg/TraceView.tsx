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
  beats,
  marks = [],
  activeMark,
  selection,
  onSelect,
}: {
  data: TraceData
  label: string
  zoom: number
  leads?: string[]
  beats?: number[] | null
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
  const heightMm = (layout.length ? layout[layout.length - 1].top + layout[layout.length - 1].height : 20) + 6
  const bucketMs = 1000 / (SPEED_MM_S * zoom)
  const paths = useMemo(
    () => layout.map((band) => ({ band, d: tracePath(data.timeMs, data.leads[band.lead] ?? [], band.zero, bucketMs) })),
    [layout, data, bucketMs],
  )
  const grid = useMemo(() => {
    const minor: string[] = []
    const major: string[] = []
    for (let x = 0; x <= widthMm; x++) (x % 5 === 0 ? major : minor).push(`M${x} 0V${heightMm - 6}`)
    for (let y = 0; y <= heightMm - 6; y++) (y % 5 === 0 ? major : minor).push(`M0 ${y}H${widthMm}`)
    return { minor: minor.join(''), major: major.join('') }
  }, [widthMm, heightMm])
  const font = Math.max(2.4, 10 / zoom)
  const seconds = Array.from({ length: Math.floor(duration / 1000) + 1 }, (_, s) => s)
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const [drag, setDrag] = useState<TimeRange | null>(null)
  const start = useRef<{ ms: number; x: number } | null>(null)

  const msAt = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const mm = (event.clientX - box.left) / zoom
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
      data-testid={`ecg-paper-${uid}`}
    >
      <title>{`${t('trace.title')} ${label} · 25 mm/s · 10 mm/mV`}</title>
      <rect className="ecg-paper-bg" x={0} y={0} width={widthMm} height={heightMm} />
      <path className="ecg-grid-minor" d={grid.minor} />
      <path className="ecg-grid-major" d={grid.major} />
      {marks.map((mark) => {
        const band = bandOf(mark.lead)
        const y = band ? band.top : 0
        const h = band ? band.height : heightMm - 6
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
        <g key={band.lead}>
          <path className="ecg-ink" d={d} />
          <text className="ecg-lead" x={1} y={band.top + font + 0.5} fontSize={font}>
            {band.lead}
          </text>
        </g>
      ))}
      {beats && layout[0] ? (
        <path
          className="ecg-beat"
          d={beats.map((ms) => `M${(msToMm(ms) - 0.7).toFixed(2)} ${layout[0].top + 0.3}h1.4l-0.7 1.3z`).join('')}
        />
      ) : null}
      {shown ? (
        <rect
          className="ecg-selection"
          x={msToMm(shown.fromMs) - (shown.toMs === shown.fromMs ? 0.25 : 0)}
          y={0}
          width={Math.max(0.5, msToMm(shown.toMs - shown.fromMs))}
          height={heightMm - 6}
        />
      ) : null}
      {seconds.map((s) => (
        <text key={s} className="ecg-time" x={msToMm(s * 1000) + 0.4} y={heightMm - 1.6} fontSize={font}>
          {new Intl.NumberFormat(locale).format(s)} s
        </text>
      ))}
    </svg>
  )
}
