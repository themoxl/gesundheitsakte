/**
 * The body figure of the body page: front and back view in an outer layer (body surface) and an organs layer,
 * and a detail plate of head and neck. A zone is tinted and carries a dot when the record has entries for it,
 * and a ring when lab values or vital signs belong to it. The figure does not keep the selection itself: the page holds it (in its address) and passes in which
 * zones to show as selected and the panel to put beside the plates.
 * Geometry: `geometry.ts`, catalogue mapping: `zones.ts`.
 */
import { useEffect, useId, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Icon } from '@/core/ui'
import { FIGURE, GROUND_Y, OUTLINE, VIEW_BOX, type Shape, type ViewId } from './geometry'
import { bringToTop } from './scroll'
import { LAYERS, shapesOf, ZONES, type FigureData, type Layer, type Zone, type ZoneStatus } from './zones'

const VIEWS: ViewId[] = ['front', 'back']
type Mark = 'direct' | 'region' | 'none'
/** Smallest tap target in CSS px (docs/design.md §8): 24 for a mouse, 44 for a finger. */
const MIN_TARGET = { fine: 24, coarse: 44 }
const BOXES: Record<Layer, readonly [number, number, number, number]> = { outer: VIEW_BOX.full, organs: VIEW_BOX.torso, head: VIEW_BOX.head }

const markOf = (status: ZoneStatus | null): Mark => (status?.marked ? 'direct' : status && status.region.wide > 0 ? 'region' : 'none')

function useZoneText() {
  const { t } = useTranslation('body')
  return useMemo(() => {
    const name = (zone: Zone, status: ZoneStatus, separator: string) =>
      zone.side ? `${status.label}${separator}${t(`figure.side.${zone.side}`)}` : status.label
    const count = (status: ZoneStatus) =>
      status.count === null
        ? t('figure.inAreas', { count: status.markedAreas })
        : status.count > 0
          ? t('overview.count', { count: status.count })
          : t('figure.none')
    const countSpoken = (status: ZoneStatus) => (status.count === 0 ? t('figure.noneSpoken') : count(status))
    const wide = (status: ZoneStatus) => t('figure.regionWide', { count: status.region.wide, label: status.region.label })
    // Lab values and vital signs: their number, or only that there are some where areas are bundled.
    const values = (status: ZoneStatus) =>
      !status.measured ? null : status.measurements ? t('measurements.count', { count: status.measurements }) : t('figure.measured')
    const spoken = (zone: Zone, status: ZoneStatus) => {
      const parts = [name(zone, status, ' '), countSpoken(status)]
      const measured = values(status)
      if (measured) parts.push(measured)
      if (!status.marked && status.region.wide > 0) parts.push(wide(status))
      return parts.join(', ')
    }
    /** For the label on the figure: "Keine Einträge · 5 Messwerte". */
    const summary = (status: ZoneStatus) => [count(status), values(status)].filter(Boolean).join(' · ')
    return { name, count, spoken, summary }
  }, [t])
}

/** CSS px per figure unit of a drawing, and the smallest tap radius in figure units that follows from it. */
function useMinTapRadius(width: number) {
  const ref = useRef<SVGSVGElement>(null)
  const [pxPerUnit, setPxPerUnit] = useState(0)
  useEffect(() => {
    const svg = ref.current
    if (!svg) return
    const measure = () => setPxPerUnit(svg.getBoundingClientRect().width / width)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(svg)
    return () => observer.disconnect()
  }, [width])
  const coarse = typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
  return { ref, minRadius: pxPerUnit > 0 ? (coarse ? MIN_TARGET.coarse : MIN_TARGET.fine) / 2 / pxPerUnit : 0 }
}

export interface FigureProps {
  view: ViewId
  layer: Layer
  data: FigureData
  /** IDs of the zones that belong to the selection (any view). */
  selected: readonly string[]
  hovered: string | null
  focused: string | null
  onSelect: (zone: Zone) => void
  onHover: (id: string | null) => void
  onFocus: (id: string | null) => void
  children?: ReactNode
}

/** One plate: the drawing of one view in one layer with its zones. Also the figure of the body filter. */
export function Figure({ view, layer, data, selected, hovered, focused, onSelect, onHover, onFocus, children }: FigureProps) {
  const { t } = useTranslation('body')
  const text = useZoneText()
  const uid = `bf${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const keysId = `${uid}-keys`
  const refs = useRef(new Map<string, SVGGElement>())
  const byPointer = useRef(false)
  // Zones whose catalogue area the server does not know stay part of the drawing but cannot be chosen.
  const zones = useMemo(() => ZONES[view][layer].filter((zone) => data.status(zone) !== null), [view, layer, data])
  const shapes = shapesOf(view, layer)
  const byShape = useMemo(() => new Map(zones.map((zone) => [zone.shape, zone])), [zones])
  const status = useMemo(() => new Map(zones.map((zone) => [zone.id, data.status(zone)])), [zones, data])
  const box = BOXES[layer]
  const tap = useMinTapRadius(box[2])
  const outline = `url(#${uid}-outline)`
  const here = (id: string | null) => (id !== null && status.has(id) ? id : null)
  const selectedHere = selected.filter((id) => status.has(id))
  const tabStop = selectedHere[0] ?? here(focused) ?? zones[0]?.id
  const hints = layer === 'outer' ? FIGURE[view].hints : layer === 'organs' ? FIGURE[view].organHints : FIGURE[view].headHints

  /** Up and down follow the reading order (top to bottom, right before left); left and right move on screen. */
  const neighbour = (from: Zone, key: string): Zone | undefined => {
    if (key === 'Home') return zones[0]
    if (key === 'End') return zones[zones.length - 1]
    if (key === 'ArrowDown' || key === 'ArrowUp') {
      return zones[(zones.indexOf(from) + (key === 'ArrowDown' ? 1 : -1) + zones.length) % zones.length]
    }
    const [x, y] = shapes[from.shape].anchors[0]
    const direction = key === 'ArrowRight' ? 1 : -1
    return zones
      .map((zone) => {
        const [zx, zy] = shapes[zone.shape].anchors[0]
        return { zone, across: (zx - x) * direction, off: Math.abs(zy - y) }
      })
      .filter((candidate) => candidate.across > 6)
      .sort((a, b) => a.across + 3 * a.off - (b.across + 3 * b.off))[0]?.zone
  }
  const onKey = (event: KeyboardEvent, zone: Zone) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelect(zone)
    } else if (['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft', 'Home', 'End'].includes(event.key)) {
      event.preventDefault()
      const next = neighbour(zone, event.key)
      if (next) refs.current.get(next.id)?.focus()
    }
  }
  const pick = (zone: Zone) => {
    onSelect(zone)
    // Keyboard focus follows the pointer (for Escape and the arrow keys) without showing a focus ring.
    byPointer.current = true
    refs.current.get(zone.id)?.focus({ preventScroll: true })
    byPointer.current = false
  }
  const visiblyFocused = (element: Element) => {
    try {
      return element.matches(':focus-visible')
    } catch {
      return true
    }
  }

  const ring = (id: string | null, kind: 'hover' | 'selected' | 'focus') => {
    const zone = zones.find((candidate) => candidate.id === id)
    if (!zone) return null
    const shape = shapes[zone.shape]
    const key = `${kind}-${zone.shape}`
    if (!shape.clipped) return <path key={key} className={`body-ring ${kind}`} d={shape.d} />
    // Body-surface zones reach beyond the body; the ring is the inner edge of "zone ∩ outline".
    return <InnerEdge key={key} className={`body-ring inner ${kind}`} id={`${uid}-ring-${key.replace(':', '-')}`} shape={shape} outline={outline} />
  }

  const pointed = here(hovered) ?? here(focused)
  // Without hover (touch) a single selected zone keeps its name and count on the figure.
  const tipZone = zones.find((zone) => zone.id === (pointed ?? (selectedHere.length === 1 ? selectedHere[0] : null)))
  const tipStatus = tipZone && status.get(tipZone.id)
  const tipAt = tipZone && shapes[tipZone.shape].anchors[0]
  // Share of the plate's width at which the label sits; near an edge it is aligned to that edge instead of centred.
  const tipX = tipAt ? (tipAt[0] - box[0]) / box[2] : 0.5
  // Tap targets lie on top of the drawing in paint order, organs "behind" others underneath, and the enlarged
  // targets of small zones last so that the smaller zone wins where two overlap.
  const hits = Object.entries(shapes)
    .flatMap(([key, shape]) => {
      const zone = byShape.get(key)
      return zone ? [{ zone, shape }] : []
    })
    .sort((a, b) => Number(b.shape.behind ?? false) - Number(a.shape.behind ?? false))
  const enlarged = hits
    .flatMap(({ zone, shape }) =>
      shape.hit ? [{ zone, cx: shape.hit[0], cy: shape.hit[1], rx: Math.max(shape.hit[2], tap.minRadius), ry: Math.max(shape.hit[3], tap.minRadius) }] : [],
    )
    .sort((a, b) => b.rx * b.ry - a.rx * a.ry)
  // The front view is a mirror for the viewer: the person's right is on the left edge of the plate.
  const edges = view === 'front' ? (['right', 'left'] as const) : (['left', 'right'] as const)
  const hitProps = (zone: Zone) => ({
    'data-zone': zone.id,
    onClick: () => pick(zone),
    onPointerEnter: (event: { pointerType: string }) => event.pointerType === 'mouse' && onHover(zone.id),
    onPointerLeave: () => onHover(null),
  })

  return (
    <figure className="body-fig" data-view={view}>
      <div className="body-fig-frame">
        <svg
          ref={tap.ref}
          className="body-fig-svg"
          viewBox={box.join(' ')}
          role="group"
          aria-label={t(layer === 'head' ? 'figure.title.head' : `figure.title.${view}`)}
          aria-describedby={keysId}
        >
          <defs>
            <clipPath id={`${uid}-outline`}>
              <path d={OUTLINE} />
            </clipPath>
            <pattern id={`${uid}-hatch`} width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(42)">
              <line className="body-hatch" x1="0" y1="0" x2="0" y2="5" />
            </pattern>
          </defs>
          {layer === 'outer' && <path className="body-ground" d={`M-112 ${GROUND_Y}H112`} />}
          <path className="body-skin" d={OUTLINE} />
          {layer !== 'outer' && (
            <>
              <path className="body-contour" d={OUTLINE} />
              <g className="body-hints">{hints.map((d, i) => <path key={i} d={d} />)}</g>
            </>
          )}
          {Object.entries(shapes).map(([key, shape]) => {
            const zone = byShape.get(key)
            const zoneStatus = zone ? status.get(zone.id) : null
            const mark = markOf(zoneStatus ?? null)
            const parts = (
              <ShapeParts
                shape={shape}
                outline={outline}
                hatch={mark === 'region' ? `url(#${uid}-hatch)` : null}
                // A marked body-surface zone gets a border of its own, so marked neighbours stay apart. Where the
                // outline is only a backdrop (organs, head and neck) it also gets its contour back.
                border={mark === 'direct' && shape.clipped ? (layer === 'outer' ? 'seam' : `${uid}-edge-${key.replace(':', '-')}`) : null}
              />
            )
            if (!zone || !zoneStatus) {
              return (
                <g key={key} className="body-zone" aria-hidden="true">
                  {parts}
                </g>
              )
            }
            return (
              <g
                key={key}
                ref={(element) => {
                  if (element) refs.current.set(zone.id, element)
                  else refs.current.delete(zone.id)
                }}
                className="body-zone"
                role="button"
                tabIndex={zone.id === tabStop ? 0 : -1}
                aria-pressed={selectedHere.includes(zone.id)}
                aria-label={text.spoken(zone, zoneStatus)}
                data-zone-id={zone.id}
                data-mark={mark}
                data-measured={zoneStatus.measured || undefined}
                data-hover={zone.id === hovered || undefined}
                onKeyDown={(event) => onKey(event, zone)}
                onFocus={(event) => onFocus(!byPointer.current && visiblyFocused(event.currentTarget) ? zone.id : null)}
                onBlur={() => onFocus(null)}
              >
                {parts}
              </g>
            )
          })}
          {layer === 'outer' && (
            <>
              <path className="body-contour" d={OUTLINE} />
              <g className="body-hints">{hints.map((d, i) => <path key={i} d={d} />)}</g>
            </>
          )}
          <g aria-hidden="true">
            {ring(here(hovered), 'hover')}
            {selectedHere.map((id) => ring(id, 'selected'))}
            {ring(here(focused), 'focus')}
          </g>
          <g className="body-dots" aria-hidden="true">
            {zones.flatMap((zone) => {
              const zoneStatus = status.get(zone.id)
              if (!zoneStatus || (!zoneStatus.marked && !zoneStatus.measured)) return []
              // A dot for entries, a ring for lab values and vital signs, the dot inside the ring for both.
              return shapes[zone.shape].anchors.map(([x, y], i) => (
                <g key={`${zone.id}-${i}`} data-kind={zoneStatus.marked && zoneStatus.measured ? 'both' : zoneStatus.marked ? 'entries' : 'values'}>
                  <path className="body-dot-rim" d={`M${x} ${y}h0`} />
                  {zoneStatus.measured && <path className="body-dot-ring" d={`M${x} ${y}h0`} />}
                  {zoneStatus.measured && <path className="body-dot-hole" d={`M${x} ${y}h0`} />}
                  {zoneStatus.marked && <path className="body-dot" d={`M${x} ${y}h0`} />}
                </g>
              ))
            })}
          </g>
          <g className="body-hits" aria-hidden="true">
            {hits.map(({ zone, shape }) => (
              <path key={zone.id} d={shape.d} clipPath={shape.clipped ? outline : undefined} {...hitProps(zone)} />
            ))}
            {enlarged.map(({ zone, cx, cy, rx, ry }) => (
              <ellipse key={zone.id} cx={cx} cy={cy} rx={rx} ry={ry} {...hitProps(zone)} />
            ))}
          </g>
        </svg>
        {tipZone && tipStatus && tipAt && (
          <span
            className="body-fig-tip"
            data-touch={!pointed || undefined}
            data-align={tipX < 0.32 ? 'start' : tipX > 0.68 ? 'end' : undefined}
            aria-hidden="true"
            style={{ '--x': `${tipX * 100}%`, '--y': `${((tipAt[1] - box[1]) / box[3]) * 100}%` } as CSSProperties}
          >
            {text.name(tipZone, tipStatus, ' · ')}
            <span className="body-fig-tip-count">{text.summary(tipStatus)}</span>
          </span>
        )}
        {children}
      </div>
      <figcaption className="body-fig-caption">
        <abbr title={t(`figure.side.${edges[0]}Full`)}>{t(`figure.side.${edges[0]}Short`)}</abbr>
        <span>{t(`figure.view.${view}`)}</span>
        <abbr title={t(`figure.side.${edges[1]}Full`)}>{t(`figure.side.${edges[1]}Short`)}</abbr>
      </figcaption>
      <span id={keysId} className="sr-only">
        {t('figure.keys')}
      </span>
    </figure>
  )
}

/** The inner edge of a body-surface zone: its own border and the stretch of the body contour it touches. */
function InnerEdge({ className, id, shape, outline }: { className: string; id: string; shape: Shape; outline: string }) {
  return (
    <g className={className}>
      <clipPath id={id} clipPath={outline}>
        <path d={shape.d} />
      </clipPath>
      <g clipPath={`url(#${id})`}>
        <path d={shape.d} />
        <path d={OUTLINE} />
      </g>
    </g>
  )
}

interface ShapePartsProps {
  shape: Shape
  outline: string
  hatch: string | null
  /** `'seam'`: a hairline along the zone's borders. Any other string: ID for a full inner edge. */
  border: string | null
}

/** The painted parts of one shape: fill, optional "somewhere in this region" hatch, border, hairlines. */
function ShapeParts({ shape, outline, hatch, border }: ShapePartsProps) {
  const clip = shape.clipped ? outline : undefined
  return (
    <>
      {shape.under && <path className="body-organ" data-tone={shape.tone} d={shape.under} />}
      <path
        className={shape.clipped ? 'body-area' : 'body-organ'}
        data-tone={shape.tone}
        data-behind={shape.behind || undefined}
        data-hollow={shape.hollow || undefined}
        d={shape.d}
        clipPath={clip}
      />
      {hatch && <path className="body-hatched" d={shape.d} clipPath={clip} fill={hatch} />}
      {border === 'seam' && <path className="body-seam" d={shape.d} clipPath={clip} />}
      {border && border !== 'seam' && <InnerEdge className="body-edge" id={border} shape={shape} outline={outline} />}
      {shape.over && <path className="body-organ" data-tone={shape.tone} d={shape.over} />}
      {shape.detail && <path className={shape.clipped ? 'body-bone' : 'body-organ-line'} d={shape.detail} />}
    </>
  )
}

/** A link in the bar or on a plate that selects something in place: whole body, or an area group such as "HNO". */
export interface FigureChoice {
  id: string
  label: string
  count: number
  to: string
  selected: boolean
}

export interface BodyFigureProps {
  data: FigureData
  layer: Layer
  /** Which view a phone shows. */
  view: ViewId
  /** Zones of the current selection in this layer (both views). */
  selected: readonly Zone[]
  /** "Whole body" entries, if there are any. */
  wholeBody: FigureChoice | null
  /** Area groups offered on the head-and-neck plate ("HNO"). */
  groups: readonly FigureChoice[]
  onLayer: (layer: Layer) => void
  onView: (view: ViewId) => void
  onZone: (zone: Zone) => void
  /** Show one view with the front/back switch, as on a phone: the panel beside it needs the room. */
  single: boolean
  /** The selection in one line for when its panel is out of sight (phone): "Knie · rechts" and "2 Einträge". */
  summary: { title: string; count: string } | null
  /** The panel beside the plates. `fill`: it is as tall as the plates and scrolls inside. */
  panel: ReactNode
  fill: boolean
}

export function BodyFigure({ data, layer, view, selected, wholeBody, groups, onLayer, onView, onZone, single, summary, panel, fill }: BodyFigureProps) {
  const { t } = useTranslation('body')
  const [hovered, setHovered] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const [panelInSight, setPanelInSight] = useState(true)
  const selectedIds = useMemo(() => selected.map((zone) => zone.id), [selected])

  // On a phone the panel is below the plate. Whether it can be seen decides if the summary bar is offered.
  useEffect(() => {
    const panelElement = panelRef.current
    if (!panelElement || typeof IntersectionObserver === 'undefined') return
    // "In sight" once a good strip of the panel has come up from the bottom edge, however tall the panel is.
    const observer = new IntersectionObserver(([entry]) => setPanelInSight(entry.isIntersecting), { rootMargin: '0px 0px -96px 0px' })
    observer.observe(panelElement)
    return () => observer.disconnect()
  }, [])

  const showPanel = () => bringToTop(panelRef.current)
  const views = layer === 'head' ? VIEWS.slice(0, 1) : VIEWS

  return (
    <section className="body-figure" aria-label={t('figure.label')} data-view={view} data-layer={layer}>
      <div className="body-figure-bar" data-single={single || undefined}>
        <div className="seg" role="group" aria-label={t('figure.layer.label')}>
          {LAYERS.map((id) => (
            <button key={id} type="button" aria-pressed={layer === id} onClick={() => onLayer(id)}>
              {t(`figure.layer.${id}`)}
            </button>
          ))}
        </div>
        {layer !== 'head' && (
          <div className="seg body-figure-views" role="group" aria-label={t('figure.view.label')}>
            {VIEWS.map((id) => (
              <button key={id} type="button" aria-pressed={view === id} onClick={() => onView(id)}>
                {t(`figure.view.${id}`)}
              </button>
            ))}
          </div>
        )}
        {wholeBody && <Choice choice={wholeBody} className="body-figure-whole" />}
      </div>
      <div className="body-figure-main" data-single={single || undefined} data-view={view}>
        <div className="body-figure-plates">
          <div className="body-figure-stage">
            {views.map((id) => (
              <Figure
                key={id}
                view={id}
                layer={layer}
                data={data}
                selected={selectedIds}
                hovered={hovered}
                focused={focused}
                onSelect={onZone}
                onHover={setHovered}
                onFocus={setFocused}
              >
                {layer === 'head' && groups.length > 0 && (
                  <div className="body-fig-groups">
                    {groups.map((group) => (
                      <Choice key={group.id} choice={group} className="body-choice" />
                    ))}
                  </div>
                )}
              </Figure>
            ))}
          </div>
          {summary && !panelInSight && (
            <div className="body-jump">
              <button type="button" className="body-jump-button" onClick={showPanel}>
                <span className="body-jump-title">{summary.title}</span>
                <span className="body-jump-count">{summary.count}</span>
                <Icon name="chevron-down" />
              </button>
            </div>
          )}
        </div>
        <div className="body-panel-slot" ref={panelRef} data-fill={fill || undefined}>
          {panel}
        </div>
      </div>
    </section>
  )
}

function Choice({ choice, className }: { choice: FigureChoice; className: string }) {
  const { t } = useTranslation('body')
  return (
    <Link className={className} to={choice.to} aria-current={choice.selected ? 'true' : undefined}>
      <span className="body-legend-mark" data-mark={choice.count > 0 ? 'direct' : 'none'} aria-hidden="true" />
      <span>{choice.label}</span>
      <span className="body-count">
        <span aria-hidden="true">{choice.count}</span>
        <span className="sr-only">{t('overview.count', { count: choice.count })}</span>
      </span>
    </Link>
  )
}
