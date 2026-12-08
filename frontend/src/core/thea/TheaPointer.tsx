/**
 * Thea points at a control (thea.md §3 "Zeigen") - port of Provider-Oberflaeche `TheaPointer.tsx` (HERKUNFT.md):
 * a ring around the element and a speech bubble with the hint ("Hier den Wert prüfen", default "Hier") and ×.
 *
 * The layer lives in its own container (`#thea-pointer`) with its own React root, independent of the Thea
 * panel. If the element sits in an open dialog, the container moves into that dialog (otherwise it would lie
 * below its top layer); else it hangs on `body`. The ring follows scrolling and resizing (per frame) and
 * disappears when the user clicks or focuses the element, presses Escape or ×, or when the element is no
 * longer usable (also when a modal dialog covers it). Clicks go through the ring to the element.
 *
 * The bubble never covers readable content (`pointerPlace.ts`). The hint is announced (`role="status"`);
 * movement only without "reduce motion".
 */
import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import i18n from '@/core/i18n'
import { isModal, refSelector, visible } from './pointerDom'
import { placePointer, readableBoxes, searchRegion, type Box, type PointerShape } from './pointerPlace'
import './pointer.css'

/** Container of the pointer layer. */
export const THEA_POINTER_ID = 'thea-pointer'

/** Gap of the ring around the element. */
const GAP = 4
const EDGE = 8
/** How long the ring must rest (e.g. after scrolling) before the bubble looks for its place. */
const SETTLE_MS = 120
/** The corner mark (only ×), like `.is-mark` in pointer.css. */
const MARK = { width: 20, height: 20 }

interface Pointing {
  element: Element
  hint: string
  id: number
}

/** Place of the bubble relative to the ring - so it moves along while scrolling until searched again. */
interface Place {
  shape: PointerShape
  dx: number
  dy: number
  width?: number
}

let pointing: Pointing | null = null
let sequence = 0
const listeners = new Set<() => void>()
let container: HTMLElement | null = null
let root: Root | null = null

function emit(): void {
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function snapshot(): Pointing | null {
  return pointing
}

/** Where the layer belongs: into the element's open dialog, else `body`. */
export function pointerHost(element: Element): HTMLElement {
  const dialog = element.closest('dialog')
  return dialog instanceof HTMLDialogElement && dialog.open ? dialog : element.ownerDocument.body
}

/** A modal dialog over the element blocks it - then there is nothing to point at. */
function covered(element: Element): boolean {
  return Array.from(element.ownerDocument.querySelectorAll('dialog[open], [aria-modal="true"]')).some(
    (dialog) => !dialog.contains(element) && !dialog.closest('[data-thea-pointer]') && isModal(dialog) && visible(dialog),
  )
}

function hostLayer(element: Element): void {
  const doc = element.ownerDocument
  if (!container || container.ownerDocument !== doc) {
    container = doc.createElement('div')
    container.id = THEA_POINTER_ID
    container.setAttribute('data-thea-pointer', '')
    container.setAttribute('data-thea', '')
    root = null
  }
  const host = pointerHost(element)
  if (container.parentElement !== host) host.append(container)
  if (!root) {
    root = createRoot(container)
    root.render(<PointerLayer />)
  }
}

function reducedMotion(view: Window | null): boolean {
  return Boolean(view?.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

/** Point at an element - an earlier pointing ends. */
export function pointAt(element: Element, hint?: string | null): void {
  if (!element.isConnected) return
  hostLayer(element)
  pointing = { element, hint: hint?.trim() || i18n.t('thea:pointer.here'), id: ++sequence }
  element.scrollIntoView?.({ block: 'center', inline: 'nearest', behavior: reducedMotion(element.ownerDocument.defaultView) ? 'auto' : 'smooth' })
  emit()
}

/** Point at `[data-thea-ref="<type:id>"]`. Returns `false` if no such (usable) element exists. */
export function pointAtRef(ref: string, hint?: string | null, doc: Document = document): boolean {
  const element = Array.from(doc.querySelectorAll(refSelector(ref))).find((candidate) => visible(candidate))
  if (!element) return false
  pointAt(element, hint)
  return true
}

/** End pointing (×, Escape, click on the element, new jump). */
export function clearPointer(): void {
  if (!pointing) return
  pointing = null
  emit()
}

/** What Thea points at right now - `null` if nothing. */
export function pointedElement(): Element | null {
  return pointing?.element ?? null
}

/** Tests only: tear the layer down. */
export function resetPointerForTest(): void {
  pointing = null
  root?.unmount()
  root = null
  container?.remove()
  container = null
}

function frameOf(view: Window): (callback: () => void) => number {
  return typeof view.requestAnimationFrame === 'function' ? (callback) => view.requestAnimationFrame(callback) : (callback) => view.setTimeout(callback, 16)
}

function cancelOf(view: Window): (handle: number) => void {
  return typeof view.cancelAnimationFrame === 'function' ? (handle) => view.cancelAnimationFrame(handle) : (handle) => view.clearTimeout(handle)
}

function sameBox(a: Box | null, b: Box): boolean {
  return Boolean(a && a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height)
}

function PointerLayer() {
  const current = useSyncExternalStore(subscribe, snapshot, snapshot)
  return (
    <>
      <div className="sr-only" role="status" aria-live="polite">
        {current ? i18n.t('thea:pointer.announce', { hint: current.hint }) : ''}
      </div>
      {current ? <PointerRing key={current.id} pointing={current} /> : null}
    </>
  )
}

function sizeOf(element: HTMLElement | null): { width: number; height: number } {
  const rect = element?.getBoundingClientRect()
  return { width: rect?.width ?? 0, height: rect?.height ?? 0 }
}

function PointerRing({ pointing: shown }: { pointing: Pointing }) {
  const layer = useRef<HTMLDivElement>(null)
  // Invisible copies at natural size: bubble (wrapping) and label (one line).
  const bubbleSize = useRef<HTMLDivElement>(null)
  const labelSize = useRef<HTMLDivElement>(null)
  const [box, setBox] = useState<Box | null>(null)
  const [screen, setScreen] = useState<{ width: number; height: number } | null>(null)
  const [place, setPlace] = useState<Place | null>(null)
  const closeLabel = i18n.t('thea:pointer.close')

  // Follow the element - once per frame, as long as it is usable.
  useEffect(() => {
    const view = shown.element.ownerDocument.defaultView ?? window
    const frame = frameOf(view)
    const cancel = cancelOf(view)
    let handle = 0
    const follow = () => {
      const element = shown.element
      if (!element.isConnected || !visible(element) || covered(element)) {
        clearPointer()
        return
      }
      // A dialog opened or closed: the layer moves along.
      const host = pointerHost(element)
      if (container && container.parentElement !== host) host.append(container)
      const rect = element.getBoundingClientRect()
      const origin = layer.current?.getBoundingClientRect()
      const next = {
        left: rect.left - (origin?.left ?? 0) - GAP,
        top: rect.top - (origin?.top ?? 0) - GAP,
        width: rect.width + 2 * GAP,
        height: rect.height + 2 * GAP,
      }
      setBox((previous) => (sameBox(previous, next) ? previous : next))
      setScreen((previous) =>
        previous && previous.width === view.innerWidth && previous.height === view.innerHeight ? previous : { width: view.innerWidth, height: view.innerHeight },
      )
      handle = frame(follow)
    }
    follow()
    return () => cancel(handle)
  }, [shown])

  // Click or focus on the element and Escape end the pointing.
  useEffect(() => {
    const doc = shown.element.ownerDocument
    const onElement = (event: Event) => {
      if (event.target instanceof Node && shown.element.contains(event.target)) clearPointer()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // First the pointer, the next Escape the dialog below.
      event.preventDefault()
      event.stopPropagation()
      clearPointer()
    }
    doc.addEventListener('pointerdown', onElement, true)
    doc.addEventListener('focusin', onElement, true)
    doc.addEventListener('keydown', onKey, true)
    return () => {
      doc.removeEventListener('pointerdown', onElement, true)
      doc.removeEventListener('focusin', onElement, true)
      doc.removeEventListener('keydown', onKey, true)
    }
  }, [shown])

  // Look for a place once the ring rests - not every frame while scrolling.
  useEffect(() => {
    const host = layer.current
    if (!box || !screen || !host) return
    const doc = shown.element.ownerDocument
    const view = doc.defaultView ?? window
    const timer = view.setTimeout(() => {
      const origin = host.getBoundingClientRect()
      const next = placePointer({
        ring: box,
        bubble: sizeOf(bubbleSize.current),
        label: sizeOf(labelSize.current),
        mark: MARK,
        view: screen,
        obstacles: readableBoxes(doc, searchRegion(box, screen), origin),
      })
      setPlace({ shape: next.shape, dx: next.left - box.left, dy: next.top - box.top, width: next.width })
    }, SETTLE_MS)
    return () => view.clearTimeout(timer)
  }, [box, screen, shown])

  const shape: PointerShape = place?.shape ?? 'bubble'
  const bubbleStyle: CSSProperties | undefined = box
    ? place
      ? { left: box.left + place.dx, top: box.top + place.dy, width: shape === 'mark' ? undefined : place.width }
      : { left: Math.max(EDGE, box.left), top: box.top + box.height + EDGE }
    : undefined
  return (
    <div className="thea-pointer" ref={layer}>
      {box ? (
        <>
          <div className="thea-pointer-ring" aria-hidden="true" style={{ left: box.left, top: box.top, width: box.width, height: box.height }} />
          <div
            // Until its place is found the bubble waits invisibly - it must not flash over the next row first.
            className={`thea-pointer-bubble is-${shape}${place ? '' : ' is-waiting'}`}
            style={bubbleStyle}
            title={shape === 'bubble' ? undefined : shown.hint}
          >
            {/* Announced via the layer's status line. */}
            <span className="thea-pointer-text" aria-hidden="true">
              {shown.hint}
            </span>
            <button type="button" className="thea-pointer-close" aria-label={closeLabel} title={closeLabel} onClick={clearPointer}>
              ×
            </button>
          </div>
          <div ref={bubbleSize} className="thea-pointer-bubble is-bubble is-measure" aria-hidden="true">
            <span className="thea-pointer-text">{shown.hint}</span>
            <span className="thea-pointer-close">×</span>
          </div>
          <div ref={labelSize} className="thea-pointer-bubble is-label is-measure" aria-hidden="true">
            <span className="thea-pointer-text">{shown.hint}</span>
            <span className="thea-pointer-close">×</span>
          </div>
        </>
      ) : null}
    </div>
  )
}
