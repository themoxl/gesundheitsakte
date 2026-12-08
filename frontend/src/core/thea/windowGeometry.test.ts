import { describe, expect, it } from 'vitest'
import { clampPill, DOCK_APP_MIN, DOCK_DEFAULT, DOCK_MIN, dockWidth, EDGE, FLOAT_HEIGHT, FLOAT_WIDTH, floatRect } from './windowGeometry'

describe('dockWidth', () => {
  it('uses the default without a wish', () => {
    expect(dockWidth(null, { width: 1600, height: 900 })).toBe(DOCK_DEFAULT)
  })
  it('never goes below the minimum', () => {
    expect(dockWidth(100, { width: 1600, height: 900 })).toBe(DOCK_MIN)
  })
  it('leaves the app enough room', () => {
    expect(dockWidth(2000, { width: 1600, height: 900 })).toBe(1600 - DOCK_APP_MIN)
  })
  it('keeps the minimum even on a narrow window', () => {
    expect(dockWidth(600, { width: 700, height: 900 })).toBe(DOCK_MIN)
  })
})

describe('floatRect', () => {
  it('defaults to the bottom right corner', () => {
    expect(floatRect(null, { width: 1600, height: 1000 })).toEqual({
      left: 1600 - FLOAT_WIDTH - 20,
      top: 1000 - FLOAT_HEIGHT - 20,
      width: FLOAT_WIDTH,
      height: FLOAT_HEIGHT,
    })
  })
  it('stays inside the view when dragged out', () => {
    const view = { width: 1200, height: 800 }
    for (const position of [
      { x: -500, y: -500 },
      { x: 5000, y: 5000 },
      { x: 1100, y: 10 },
    ]) {
      const rect = floatRect(position, view)
      expect(rect.left).toBeGreaterThanOrEqual(EDGE)
      expect(rect.top).toBeGreaterThanOrEqual(EDGE)
      expect(rect.left + rect.width).toBeLessThanOrEqual(view.width - EDGE)
      expect(rect.top + rect.height).toBeLessThanOrEqual(view.height - EDGE)
    }
  })
  it('shrinks on small screens', () => {
    const rect = floatRect(null, { width: 400, height: 500 })
    expect(rect.width).toBe(400 - 2 * EDGE)
    expect(rect.height).toBe(500 - 2 * EDGE)
  })
})

describe('clampPill', () => {
  it('keeps null as the default corner and clamps positions', () => {
    const view = { width: 1000, height: 700 }
    expect(clampPill(null, view, { width: 120, height: 40 })).toBeNull()
    expect(clampPill({ x: 990, y: -20 }, view, { width: 120, height: 40 })).toEqual({ x: 1000 - 120 - EDGE, y: EDGE })
  })
})
