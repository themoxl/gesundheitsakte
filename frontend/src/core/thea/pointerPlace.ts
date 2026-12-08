/**
 * Where the speech bubble goes when Thea points (`TheaPointer.tsx`) - port of Provider-Oberflaeche
 * `theaZeigerPlatz.ts` (see HERKUNFT.md): close to the ring, but never over readable content.
 *
 * Searched all around, the nearest free spot wins: below, above, beside and further along the same row.
 * First for the bubble. If text is everywhere (a table), a one-line label sits on the bottom or top edge of
 * the ring - half in the cell padding, half in the gap to the next row. If there is no room for that either,
 * only a small × marks a corner of the ring; the hint is then the tooltip (it is announced anyway).
 *
 * "Readable" is visible text plus inputs, images, icons and embedded frames.
 */

export interface Box {
  left: number
  top: number
  width: number
  height: number
}

/** Speech bubble · one-line label beside the ring · label on the ring edge · only × at the corner. */
export type PointerShape = 'bubble' | 'label' | 'edge' | 'mark'

export interface PointerPlace {
  shape: PointerShape
  left: number
  top: number
  /** Width of bubble or label as measured or shortened (then with "…"); the mark has its own. */
  width?: number
}

interface Size {
  width: number
  height: number
}

export interface PointerPlaceInput {
  /** The ring around the element. */
  ring: Box
  /** Natural size of the bubble (wrapping, at most 280 px wide). */
  bubble: Size
  /** Natural size of the one-line label. */
  label: Size
  /** Size of the corner mark (only ×). */
  mark: Size
  /** The pointer layer - the window. */
  view: Size
  /** Readable content nearby (`readableBoxes`), in layer coordinates. */
  obstacles: readonly Box[]
}

/** Gap between bubble and ring. */
const GAP = 6
/** Gap between label and ring - small so it fits a row gap. */
const TIGHT = 2
/** Distance to the window edge. */
const EDGE = 8
/** Search step. */
const STEP = 8
/** How far from the ring we still search - further away the label no longer visibly belongs to it. */
export const REACH = 360
/** Widest label; longer text ends with "…". */
export const LABEL_MAX = 480
/** Narrow label as the last shape before the corner mark. */
const LABEL_NARROW = 220
/** Air around readable content. */
const AIR = 2

function intersects(a: Box, b: Box, air = 0): boolean {
  return a.left < b.left + b.width + air && b.left - air < a.left + a.width && a.top < b.top + b.height + air && b.top - air < a.top + a.height
}

function distance(a: Box, b: Box): number {
  const dx = Math.max(0, b.left - (a.left + a.width), a.left - (b.left + b.width))
  const dy = Math.max(0, b.top - (a.top + a.height), a.top - (b.top + b.height))
  return Math.hypot(dx, dy)
}

/** Spots around the ring, from the ring outwards. */
function* spots(ring: Box, width: number, height: number, gap: number): Generator<{ left: number; top: number }> {
  const below = ring.top + ring.height + gap
  const above = ring.top - gap - height
  const right = ring.left + ring.width + gap
  const left = ring.left - gap - width
  // Beside: top, middle or bottom aligned with the ring - so the label stays at the height of its row.
  const beside = [ring.top, ring.top + (ring.height - height) / 2, ring.top + ring.height - height]
  for (let offset = 0; offset <= REACH; offset += STEP) {
    for (const top of [below, above]) {
      yield { left: ring.left + offset, top }
      if (offset) yield { left: ring.left - offset, top }
    }
    for (const top of beside) {
      yield { left: right + offset, top }
      yield { left: left - offset, top }
    }
  }
}

/** Spots on the ring edge: bottom or top, indented left or right aligned. */
function* edgeSpots(ring: Box, width: number, height: number): Generator<{ left: number; top: number }> {
  for (const top of [ring.top + ring.height - height / 2, ring.top - height / 2]) {
    yield { left: ring.left + EDGE, top }
    yield { left: ring.left + ring.width - EDGE - width, top }
  }
}

/** The nearest free spot for bubble or label - otherwise the corner mark at a free corner. */
export function placePointer({ ring, bubble, label, mark, view, obstacles }: PointerPlaceInput): PointerPlace {
  const inside = (box: Box) => box.left >= EDGE && box.top >= EDGE && box.left + box.width <= view.width - EDGE && box.top + box.height <= view.height - EDGE
  const clear = (box: Box) => obstacles.every((obstacle) => !intersects(box, obstacle, AIR))
  const labelWidth = Math.min(label.width, LABEL_MAX)
  const narrowed = labelWidth < label.width
  // Penalties order the shapes: bubble close to the ring, then the label on the edge, then the label beside; shortened last.
  const shapes: Array<{ shape: PointerShape; width: number; height: number; penalty: number; spots: () => Iterable<{ left: number; top: number }> }> = [
    { shape: 'bubble', width: bubble.width, height: bubble.height, penalty: 0, spots: () => spots(ring, bubble.width, bubble.height, GAP) },
    { shape: 'edge', width: labelWidth, height: label.height, penalty: narrowed ? 150 : 30, spots: () => edgeSpots(ring, labelWidth, label.height) },
    { shape: 'label', width: labelWidth, height: label.height, penalty: narrowed ? 160 : 40, spots: () => spots(ring, labelWidth, label.height, TIGHT) },
  ]
  if (labelWidth > LABEL_NARROW) {
    shapes.push({ shape: 'edge', width: LABEL_NARROW, height: label.height, penalty: 150, spots: () => edgeSpots(ring, LABEL_NARROW, label.height) })
    shapes.push({ shape: 'label', width: LABEL_NARROW, height: label.height, penalty: 160, spots: () => spots(ring, LABEL_NARROW, label.height, TIGHT) })
  }

  let best: { score: number; place: PointerPlace } | null = null
  for (const shape of shapes) {
    if (!(shape.width > 0 && shape.height > 0)) continue
    for (const spot of shape.spots()) {
      const box = { ...spot, width: shape.width, height: shape.height }
      // Closeness counts; at equal distance the spot flush below the ring.
      const score = distance(box, ring) + shape.penalty + Math.abs(spot.left - ring.left) * 0.05
      if (best && score >= best.score) continue
      // Only the label on the edge may reach into the ring - never over the element's text.
      if (!inside(box) || !clear(box) || (shape.shape !== 'edge' && intersects(box, ring))) continue
      best = { score, place: { shape: shape.shape, left: spot.left, top: spot.top, width: shape.width } }
    }
  }
  if (best) return best.place

  // No room anywhere: only mark the edge - the × half on a free corner of the ring.
  const corners = [
    { left: ring.left + ring.width - mark.width / 2, top: ring.top - mark.height / 2 },
    { left: ring.left + ring.width - mark.width / 2, top: ring.top + ring.height - mark.height / 2 },
    { left: ring.left - mark.width / 2, top: ring.top - mark.height / 2 },
    { left: ring.left - mark.width / 2, top: ring.top + ring.height - mark.height / 2 },
  ]
  const corner =
    corners.find((spot) => {
      const box = { ...spot, ...mark }
      return inside(box) && obstacles.every((obstacle) => !intersects(box, obstacle))
    }) ?? corners[0]
  return {
    shape: 'mark',
    left: Math.max(EDGE, Math.min(corner.left, view.width - EDGE - mark.width)),
    top: Math.max(EDGE, Math.min(corner.top, view.height - EDGE - mark.height)),
  }
}

/** What counts as readable, without looking into the text. */
const BLOCKS = 'input:not([type="hidden"]), textarea, select, img, svg, canvas, video, iframe, [role="img"]'
const IGNORED = 'script, style, template, noscript, .sr-only, [data-thea-pointer]'

/**
 * Readable content inside `region` as boxes relative to `origin` (the pointer layer). Subtrees whose box
 * lies completely outside are skipped. Without layout (jsdom) there are no boxes - then everything is free.
 */
export function readableBoxes(doc: Document, region: Box, origin: { left: number; top: number }): Box[] {
  const found: Box[] = []
  const range = doc.createRange()
  if (!doc.body || typeof range.getClientRects !== 'function') return found
  const add = (rect: { left: number; top: number; width: number; height: number }) => {
    const box = { left: rect.left - origin.left, top: rect.top - origin.top, width: rect.width, height: rect.height }
    if (box.width > 0 && box.height > 0 && intersects(box, region)) found.push(box)
  }
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (node.nodeType === Node.TEXT_NODE) return node.nodeValue?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT
      const element = node as Element
      if (element.matches(IGNORED)) return NodeFilter.FILTER_REJECT
      const rect = element.getBoundingClientRect()
      if (element.matches(BLOCKS)) {
        add(rect)
        return NodeFilter.FILTER_REJECT
      }
      // A box completely outside the region: its content is there too (apart from rare positioned children).
      const box = { left: rect.left - origin.left, top: rect.top - origin.top, width: rect.width, height: rect.height }
      if (box.width > 0 && box.height > 0 && !intersects(box, region)) return NodeFilter.FILTER_REJECT
      return NodeFilter.FILTER_SKIP
    },
  })
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    range.selectNodeContents(node)
    for (const rect of Array.from(range.getClientRects())) add(rect)
  }
  range.detach?.()
  return found
}

/** The region `placePointer` searches - no need to collect more readable content. */
export function searchRegion(ring: Box, view: Size): Box {
  const left = Math.max(0, ring.left - REACH - LABEL_MAX)
  const top = Math.max(0, ring.top - REACH - 80)
  const right = Math.min(view.width, ring.left + ring.width + REACH + LABEL_MAX)
  const bottom = Math.min(view.height, ring.top + ring.height + REACH + 80)
  return { left, top, width: Math.max(0, right - left), height: Math.max(0, bottom - top) }
}
