/**
 * Window geometry of the Thea panel - port of Provider-Oberflaeche `TheaFenster.tsx` (`schwebeRahmen`,
 * `dockBreite`, see HERKUNFT.md). Docked: width between DOCK_MIN and "window minus room for the app".
 * Floating: 440 × 660, always kept inside the visible area.
 */
import { DOCK_DEFAULT, DOCK_MIN, type TheaPoint } from './prefs'

export { DOCK_DEFAULT, DOCK_MIN }
export const FLOAT_WIDTH = 440
export const FLOAT_HEIGHT = 660
/** Distance to the window edge */
export const EDGE = 8
/** Docked: room the app keeps at least */
export const DOCK_APP_MIN = 480
/** Keyboard step at the resize handle (←/→) */
export const DOCK_STEP = 20

export interface ViewSize {
  width: number
  height: number
}

export interface Rect {
  left: number
  top: number
  width: number
  height: number
}

export function viewSize(): ViewSize {
  return { width: window.innerWidth, height: window.innerHeight }
}

/** Floating window rect: wished position (or bottom right) clamped into the view. */
export function floatRect(position: TheaPoint | null, view: ViewSize): Rect {
  const width = Math.max(0, Math.min(FLOAT_WIDTH, view.width - 2 * EDGE))
  const height = Math.max(0, Math.min(FLOAT_HEIGHT, view.height - 2 * EDGE))
  const x = position ? position.x : view.width - width - 20
  const y = position ? position.y : view.height - height - 20
  return {
    left: Math.max(EDGE, Math.min(x, view.width - width - EDGE)),
    top: Math.max(EDGE, Math.min(y, view.height - height - EDGE)),
    width,
    height,
  }
}

/** Docked width: wished or default, between DOCK_MIN and what leaves the app enough room. */
export function dockWidth(wish: number | null | undefined, view: ViewSize): number {
  const largest = Math.max(DOCK_MIN, view.width - DOCK_APP_MIN)
  return Math.round(Math.min(largest, Math.max(DOCK_MIN, wish ?? DOCK_DEFAULT)))
}

/** Pill position clamped into the view (`null` stays `null` = default corner). */
export function clampPill(position: TheaPoint | null, view: ViewSize, size: { width: number; height: number }): TheaPoint | null {
  if (!position) return null
  return {
    x: Math.max(EDGE, Math.min(position.x, view.width - size.width - EDGE)),
    y: Math.max(EDGE, Math.min(position.y, view.height - size.height - EDGE)),
  }
}
