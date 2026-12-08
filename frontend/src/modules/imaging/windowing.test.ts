import { describe, expect, it } from 'vitest'
import {
  autoWindow,
  clampZoom,
  dragWindow,
  fullRange,
  imageRect,
  minWidth,
  normalizeVoi,
  renderRgba,
  startingSeries,
  toImagePoint,
  voiValue,
  windowPresets,
} from './windowing'

describe('VOI functions (DICOM PS3.3 C.11.2.1.2)', () => {
  it('LINEAR uses c - 0.5 and w - 1 and clips', () => {
    // c = 100, w = 51 -> linear between 74.5 and 124.5
    expect(voiValue(74.5, 100, 51, 'LINEAR')).toBe(0)
    expect(voiValue(124.5, 100, 51, 'LINEAR')).toBe(255)
    expect(voiValue(99.5, 100, 51, 'LINEAR')).toBeCloseTo(127.5, 6)
    expect(voiValue(-1000, 100, 51, 'LINEAR')).toBe(0)
    expect(voiValue(1000, 100, 51, 'LINEAR')).toBe(255)
  })

  it('LINEAR with width 1 is a threshold at c - 0.5', () => {
    expect(voiValue(99.5, 100, 1, 'LINEAR')).toBe(0)
    expect(voiValue(99.51, 100, 1, 'LINEAR')).toBe(255)
  })

  it('LINEAR with width < 1 falls back to the exact formula', () => {
    expect(voiValue(100, 100, 0.5, 'LINEAR')).toBeCloseTo(127.5, 6)
  })

  it('LINEAR_EXACT maps c - w/2 .. c + w/2 to 0..255', () => {
    expect(voiValue(75, 100, 50, 'LINEAR_EXACT')).toBe(0)
    expect(voiValue(125, 100, 50, 'LINEAR_EXACT')).toBe(255)
    expect(voiValue(100, 100, 50, 'LINEAR_EXACT')).toBeCloseTo(127.5, 6)
    expect(voiValue(87.5, 100, 50, 'LINEAR_EXACT')).toBeCloseTo(63.75, 6)
  })

  it('SIGMOID is 255 / (1 + exp(-4 (x - c) / w))', () => {
    expect(voiValue(100, 100, 50, 'SIGMOID')).toBeCloseTo(127.5, 6)
    expect(voiValue(125, 100, 50, 'SIGMOID')).toBeCloseTo(255 / (1 + Math.exp(-2)), 6)
    expect(voiValue(-1e9, 100, 50, 'SIGMOID')).toBeLessThan(1e-6)
    expect(voiValue(1e9, 100, 50, 'SIGMOID')).toBeCloseTo(255, 6)
  })

  it('renderRgba matches voiValue, inverts MONOCHROME1 and sets alpha', () => {
    const pixels = new Float32Array([0, 50, 100, 150, 200])
    for (const voi of ['LINEAR', 'LINEAR_EXACT', 'SIGMOID'] as const) {
      const rgba = new Uint8ClampedArray(pixels.length * 4)
      renderRgba(pixels, rgba, 100, 101, voi, false)
      pixels.forEach((value, i) => {
        expect(rgba[i * 4]).toBe(Math.round(Math.min(255, Math.max(0, voiValue(value, 100, 101, voi)))))
        expect(rgba[i * 4 + 1]).toBe(rgba[i * 4])
        expect(rgba[i * 4 + 3]).toBe(255)
      })
      const inverted = new Uint8ClampedArray(pixels.length * 4)
      renderRgba(pixels, inverted, 100, 101, voi, true)
      pixels.forEach((_value, i) => expect(Math.abs(inverted[i * 4] - (255 - rgba[i * 4]))).toBeLessThanOrEqual(1))
    }
    const threshold = new Uint8ClampedArray(8)
    renderRgba(new Float32Array([99, 100]), threshold, 100, 1, 'LINEAR', false)
    expect([threshold[0], threshold[4]]).toEqual([0, 255])
  })

  it('normalizes unknown VOI names to LINEAR', () => {
    expect(normalizeVoi('sigmoid')).toBe('SIGMOID')
    expect(normalizeVoi('LINEAR_EXACT')).toBe('LINEAR_EXACT')
    expect(normalizeVoi('LUT')).toBe('LINEAR')
    expect(normalizeVoi(null)).toBe('LINEAR')
  })
})

describe('window drag and automatic windows', () => {
  it('drags like DICOM-Viewer: dx changes the width exponentially, dy moves the center', () => {
    const next = dragWindow({ center: 500, width: 1000 }, 165, 23, 'LINEAR', 1000)
    expect(next.width).toBeCloseTo(1000 * Math.E, 6)
    expect(next.center).toBeCloseTo(500 - 100, 6)
  })

  it('keeps a minimum width of 1 for DICOM LINEAR windows, else 1e-8', () => {
    expect(minWidth('LINEAR', 400)).toBe(1)
    expect(minWidth('LINEAR', 0.5)).toBe(1e-8)
    expect(minWidth('SIGMOID', 400)).toBe(1e-8)
    expect(dragWindow({ center: 0, width: 2 }, -5000, 0, 'LINEAR', 400).width).toBe(1)
    expect(dragWindow({ center: 0, width: 2 }, -5000, 0, 'LINEAR_EXACT', 400).width).toBe(1e-8)
  })

  it('computes the 0.5-99.5 % window and the full range', () => {
    const values = new Float32Array(1000)
    for (let i = 0; i < values.length; i++) values[i] = i
    values[999] = 1e6 // outlier is ignored by the percentile window
    const auto = autoWindow(values)
    expect(auto.center).toBeGreaterThan(450)
    expect(auto.center).toBeLessThan(550)
    expect(auto.width).toBeLessThan(1100)
    expect(fullRange(values)).toEqual({ center: 500000, width: 1e6 })
    expect(autoWindow(new Float32Array([7, 7, 7])).width).toBeGreaterThan(0)
    expect(fullRange(new Float32Array([Number.NaN]))).toEqual({ center: 0.5, width: 1 })
  })
})

describe('geometry', () => {
  it('places the image with physical aspect ratio, zoom and pan', () => {
    const rect = imageRect({ cols: 100, rows: 100, spacingX: 1, spacingY: 2 }, { width: 600, height: 400 }, 1, { x: 0, y: 0 })!
    expect(rect.height / rect.width).toBeCloseTo(2, 6)
    expect(rect.x + rect.width / 2).toBeCloseTo(300, 6)
    const zoomed = imageRect({ cols: 100, rows: 100, spacingX: 1, spacingY: 2 }, { width: 600, height: 400 }, 2, { x: 10, y: -5 })!
    expect(zoomed.width).toBeCloseTo(rect.width * 2, 6)
    expect(zoomed.x + zoomed.width / 2).toBeCloseTo(310, 6)
    expect(imageRect({ cols: 10, rows: 10, spacingX: 1, spacingY: 1 }, { width: 0, height: 0 }, 1, { x: 0, y: 0 })).toBeNull()
  })

  it('converts stage coordinates to relative image points', () => {
    const rect = { x: 10, y: 20, width: 100, height: 50 }
    expect(toImagePoint(rect, 60, 45)).toEqual({ x: 0.5, y: 0.5 })
    expect(toImagePoint(rect, 5, 45)).toBeNull()
    expect(clampZoom(20)).toBe(8)
    expect(clampZoom(0.01)).toBe(0.125)
  })
})

describe('presets and series choice', () => {
  it('lists DICOM windows, defaults and CT presets only for CT', () => {
    const mr = windowPresets({ modality: 'MR', windows: [{ center: 600, width: 1200, explanation: 'STANDARD' }, { center: 1, width: 2 }] })
    expect(mr.map((p) => p.id)).toEqual(['default', 'dicom-0', 'dicom-1', 'auto', 'full'])
    expect(mr[1].label).toBe('STANDARD')
    expect(mr[2].labelKey).toBe('presets.dicom')
    const ct = windowPresets({ modality: 'CT', windows: [] })
    expect(ct.some((p) => p.id === 'ct-bone')).toBe(true)
  })

  it('starts with FLAIR axial, then T2, skipping localizers (DICOM-Viewer)', () => {
    const list = [
      { id: 'a', label: 'Localizer', orientation: 'mixed', frameCount: 3 },
      { id: 'b', label: 'T2 tra', orientation: 'axial', frameCount: 20 },
      { id: 'c', label: 'FLAIR cor', orientation: 'coronal', frameCount: 20 },
    ]
    expect(startingSeries(list)?.id).toBe('b')
    expect(startingSeries([...list, { id: 'd', label: 'FLAIR tra', orientation: 'axial', frameCount: 20 }])?.id).toBe('d')
    expect(startingSeries([{ id: 'x', label: 'Scout', orientation: '', frameCount: 1 }])?.id).toBe('x')
  })
})
