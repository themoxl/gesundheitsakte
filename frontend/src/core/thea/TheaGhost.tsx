/**
 * Thea's figures (Prisma, Orbit, Vektor, Pulsar) - port of Thea `TheaGhost.tsx` (see HERKUNFT.md).
 *
 * The SVGs live with their styles and animations under `ghosts/`. Whether they move is decided by
 * `data-motion` only (Thea preference "Bewegung"). Several ghosts on one page need unique ids (gradients,
 * filters, titles): `createGhost` prefixes every id and rewrites all `url(#…)` references.
 * State, motion and detail level are `data-*` attributes on the SVG; a state change only swaps attributes
 * so transitions run. The ghost is decoration: the state is always shown next to it as text.
 */
import { useEffect, useLayoutEffect, useRef, type CSSProperties } from 'react'
import orbitSource from './ghosts/orbit.svg?raw'
import prismaSource from './ghosts/prisma.svg?raw'
import pulsarSource from './ghosts/pulsar.svg?raw'
import vektorSource from './ghosts/vektor.svg?raw'
import { isConcept, paletteStyle, type TheaConcept, type TheaMood, type TheaPalette } from './palettes'
import './ghost-poses.css'

const SOURCES: Record<TheaConcept, string> = { prisma: prismaSource, orbit: orbitSource, vektor: vektorSource, pulsar: pulsarSource }

let instanceCounter = 0

/** Make every id and reference of a cloned SVG unique (like `createGhost()` of the study). */
export function uniqueIds(svg: SVGSVGElement, prefix: string): void {
  const idMap = new Map<string, string>()
  svg.querySelectorAll('[id]').forEach((node) => idMap.set(node.id, prefix + node.id))
  // Full local url(#…) references including the closing bracket - via the map, so an id that starts
  // with another id is never half replaced.
  const remapUrls = (value: string) =>
    value.replace(/url\(\s*(['"]?)#([^)'"\s]+)\1\s*\)/g, (reference, quote: string, id: string) =>
      idMap.has(id) ? `url(${quote}#${idMap.get(id)}${quote})` : reference,
    )
  for (const node of [svg, ...Array.from(svg.querySelectorAll('*'))]) {
    for (const attribute of Array.from(node.attributes)) {
      let value = attribute.value
      if (attribute.name === 'id' && idMap.has(value)) value = idMap.get(value) as string
      else if (attribute.name === 'aria-labelledby' || attribute.name === 'aria-describedby')
        value = value
          .split(/\s+/)
          .map((id) => idMap.get(id) ?? id)
          .join(' ')
      else {
        value = remapUrls(value)
        if (value.startsWith('#') && idMap.has(value.slice(1))) value = `#${idMap.get(value.slice(1))}`
      }
      if (value !== attribute.value) node.setAttribute(attribute.name, value)
    }
    if (node.tagName.toLowerCase() === 'style') node.textContent = remapUrls(node.textContent ?? '')
  }
}

/** A new ghost as SVG element - with unique ids. `null` if the source cannot be parsed. */
export function createGhost(concept: TheaConcept, doc: Document = document): SVGSVGElement | null {
  let source: Element | null = null
  try {
    const parsed = new DOMParser().parseFromString(SOURCES[concept], 'image/svg+xml')
    source = parsed.documentElement
  } catch {
    return null
  }
  if (!source || source.nodeName.toLowerCase() !== 'svg') return null
  const svg = doc.importNode(source, true) as unknown as SVGSVGElement
  uniqueIds(svg, `thea-${++instanceCounter}-`)
  const flare = doc.createElementNS('http://www.w3.org/2000/svg', 'path')
  const center = concept === 'prisma' ? '212 207' : '201 200'
  const lens = doc.createElementNS('http://www.w3.org/2000/svg', 'g')
  lens.setAttribute('transform', `translate(${center})`)
  flare.setAttribute('class', 'ghost-flare')
  flare.setAttribute('d', 'M-60 0 -4 -1.5 0 -7 2 -1.5 60 0 3 1.5 0 7 -3 1.5Z')
  flare.setAttribute('fill', 'var(--ghost-core-light)')
  lens.append(flare)
  svg.append(lens)
  // Decoration only: the state is written next to it.
  svg.setAttribute('aria-hidden', 'true')
  svg.setAttribute('focusable', 'false')
  svg.removeAttribute('role')
  return svg
}

/** How far the ghost grows at full voice - more when small so it stays visible in the 22 px head. */
export function pulseAmount(size: number): number {
  return size <= 28 ? 0.32 : size <= 56 ? 0.2 : 0.12
}
/** RMS below which nothing counts as "full voice" - noise and decay do not pulse up. */
const PEAK_FLOOR = 0.04

/** One frame: pulse strength (0…1) from the level now and the running state (fast attack, soft decay). */
export function pulseStep(now: number, state: { envelope: number; peak: number }): number {
  const level = Math.max(0, Number.isFinite(now) ? now : 0)
  state.envelope = level > state.envelope ? state.envelope + 0.5 * (level - state.envelope) : state.envelope * 0.88
  state.peak = Math.max(PEAK_FLOOR, level, state.peak * 0.995)
  return Math.min(1, state.envelope / state.peak)
}

export interface TheaGhostProps {
  concept?: TheaConcept
  /** Ghost state (alias of Thea `mood`) */
  state?: TheaMood | string
  motion?: boolean
  size?: number
  /** Colour world: sets the `--ghost-*` variables on the host */
  palette?: TheaPalette
  /** Voice/microphone level (RMS, 0 = silent), read once per frame while speaking/listening */
  level?: () => number
}

const KNOWN_MOODS = new Set(['ready', 'listening', 'thinking', 'speaking', 'waiting'])

export function TheaGhost({ concept = 'prisma', state = 'ready', motion = true, size = 34, palette, level }: TheaGhostProps) {
  const host = useRef<HTMLSpanElement>(null)
  const ghost = useRef<SVGSVGElement | null>(null)
  const shape: TheaConcept = isConcept(concept) ? concept : 'prisma'
  const mood = KNOWN_MOODS.has(state) ? state : 'ready'

  // New figure: clone again. State and motion are set by the next effect.
  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const svg = createGhost(shape)
    ghost.current = svg
    element.replaceChildren(...(svg ? [svg] : []))
    return () => {
      ghost.current = null
    }
  }, [shape])

  useLayoutEffect(() => {
    const svg = ghost.current
    if (!svg) return
    svg.dataset.state = mood
    svg.dataset.motion = motion ? 'on' : 'off'
    // At 16 and 28 px fine material details drop out, the state signals stay.
    svg.dataset.detail = size <= 28 ? 'compact' : 'full'
    svg.style.width = `${size}px`
    svg.style.height = `${size}px`
  }, [shape, mood, motion, size])

  // Pulse with the voice - once per frame, without re-rendering React.
  useEffect(() => {
    const element = host.current
    if (!element || !level || (mood !== 'speaking' && mood !== 'listening') || !motion) return
    if (typeof window.requestAnimationFrame !== 'function') return
    const amount = pulseAmount(size)
    const pulse = { envelope: 0, peak: PEAK_FLOOR }
    let frame = 0
    const draw = () => {
      const strength = pulseStep(level(), pulse)
      element.style.transform = `scale(${(1 + amount * strength).toFixed(3)})`
      element.style.filter = `brightness(${(1 + 0.45 * strength).toFixed(3)})`
      frame = window.requestAnimationFrame(draw)
    }
    frame = window.requestAnimationFrame(draw)
    return () => {
      window.cancelAnimationFrame(frame)
      element.style.transform = ''
      element.style.filter = ''
    }
  }, [level, mood, motion, size])

  const style = { width: size, height: size, ...(palette ? paletteStyle(palette) : {}) } as CSSProperties
  return (
    <span
      ref={host}
      className="thea-ghost-host"
      data-concept={shape}
      data-idle-motion={motion && mood === 'ready' ? 'on' : undefined}
      style={style}
      aria-hidden="true"
    />
  )
}
