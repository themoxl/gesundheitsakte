/**
 * Grayscale presentation math, ported from DICOM-Viewer (`web/app.js` colorPixels / imageRect / window drag).
 *
 * VOI functions follow DICOM PS3.3 C.11.2.1.2 exactly like the backend (`imaging/dicom.py` apply_voi):
 *   LINEAR        w >= 1: x <= c-0.5-(w-1)/2 -> 0, x > c-0.5+(w-1)/2 -> 255, else ((x-(c-0.5))/(w-1)+0.5)*255
 *                 w == 1: threshold at c-0.5
 *   LINEAR_EXACT  ((x-c)/w+0.5)*255, clipped
 *   SIGMOID       255/(1+exp(-4(x-c)/w))
 * MONOCHROME1 images are inverted after the VOI function.
 */

export type VoiFunction = 'LINEAR' | 'LINEAR_EXACT' | 'SIGMOID'

export interface WindowState {
  center: number
  width: number
}

export function normalizeVoi(value: string | null | undefined): VoiFunction {
  const name = (value ?? '').toUpperCase()
  return name === 'LINEAR_EXACT' || name === 'SIGMOID' ? name : 'LINEAR'
}

/** One value -> 0..255 (not rounded). */
export function voiValue(x: number, center: number, width: number, voi: VoiFunction): number {
  if (voi === 'SIGMOID') {
    const w = Math.max(width, 1e-12)
    return 255 / (1 + Math.exp(Math.max(-80, Math.min(80, (-4 * (x - center)) / w))))
  }
  if (voi === 'LINEAR' && width >= 1) {
    if (width === 1) return x > center - 0.5 ? 255 : 0
    const level = (x - (center - 0.5)) / (width - 1) + 0.5
    return Math.max(0, Math.min(1, level)) * 255
  }
  const w = Math.max(width, 1e-12) // LINEAR_EXACT (and LINEAR with width < 1)
  const level = (x - center) / w + 0.5
  return Math.max(0, Math.min(1, level)) * 255
}

/** Render float values into an RGBA buffer (alpha 255). */
export function renderRgba(
  pixels: Float32Array,
  rgba: Uint8ClampedArray,
  center: number,
  width: number,
  voi: VoiFunction,
  inverted: boolean,
): void {
  const n = pixels.length
  if (voi === 'LINEAR' || voi === 'LINEAR_EXACT') {
    // fast path: linear mapping with the same clipping as voiValue
    const linear = voi === 'LINEAR' && width >= 1
    if (linear && width === 1) {
      const threshold = center - 0.5
      for (let i = 0, j = 0; i < n; i++, j += 4) {
        let v = pixels[i] > threshold ? 255 : 0
        if (inverted) v = 255 - v
        rgba[j] = rgba[j + 1] = rgba[j + 2] = v
        rgba[j + 3] = 255
      }
      return
    }
    const mid = linear ? center - 0.5 : center
    const span = linear ? width - 1 : Math.max(width, 1e-12)
    const scale = 255 / span
    for (let i = 0, j = 0; i < n; i++, j += 4) {
      let v = (pixels[i] - mid) * scale + 127.5
      v = v < 0 ? 0 : v > 255 ? 255 : v
      if (inverted) v = 255 - v
      rgba[j] = rgba[j + 1] = rgba[j + 2] = v
      rgba[j + 3] = 255
    }
    return
  }
  for (let i = 0, j = 0; i < n; i++, j += 4) {
    let v = voiValue(pixels[i], center, width, voi)
    if (inverted) v = 255 - v
    rgba[j] = rgba[j + 1] = rgba[j + 2] = v
    rgba[j + 3] = 255
  }
}

/** Smallest allowed width while dragging (DICOM-Viewer): 1 for DICOM LINEAR windows, else 1e-8. */
export function minWidth(voi: VoiFunction, defaultWidth: number): number {
  return voi === 'LINEAR' && defaultWidth >= 1 ? 1 : 1e-8
}

/** Window drag (DICOM-Viewer): horizontal = width (exponential), vertical = center. */
export function dragWindow(start: WindowState, dx: number, dy: number, voi: VoiFunction, defaultWidth: number): WindowState {
  return {
    width: Math.max(minWidth(voi, defaultWidth), start.width * Math.exp(dx / 165)),
    center: start.center - (dy * start.width) / 230,
  }
}

function sample(pixels: Float32Array, limit = 65536): number[] {
  const step = Math.max(1, Math.floor(pixels.length / limit))
  const out: number[] = []
  for (let i = 0; i < pixels.length; i += step) {
    const v = pixels[i]
    if (Number.isFinite(v)) out.push(v)
  }
  return out
}

function percentile(sorted: number[], p: number): number {
  if (!sorted.length) return 0
  const pos = (sorted.length - 1) * p
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}

/** 0.5-99.5 % percentile window (sampled), like the backend's automatic window. */
export function autoWindow(pixels: Float32Array): WindowState {
  const values = sample(pixels).sort((a, b) => a - b)
  if (!values.length) return { center: 0.5, width: 1 }
  let low = percentile(values, 0.005)
  let high = percentile(values, 0.995)
  if (high <= low) {
    low = values[0]
    high = values[values.length - 1]
  }
  return { center: (high + low) / 2, width: Math.max(high - low, 1e-6) }
}

/** Full value range (min..max). */
export function fullRange(pixels: Float32Array): WindowState {
  let min = Infinity
  let max = -Infinity
  for (let i = 0; i < pixels.length; i++) {
    const v = pixels[i]
    if (!Number.isFinite(v)) continue
    if (v < min) min = v
    if (v > max) max = v
  }
  if (!Number.isFinite(min)) return { center: 0.5, width: 1 }
  return { center: (max + min) / 2, width: Math.max(max - min, 1e-6) }
}

export interface Rect {
  x: number
  y: number
  width: number
  height: number
}

/** Image placement on the stage (DICOM-Viewer imageRect): physical aspect, padding, zoom, pan. */
export function imageRect(
  frame: { cols: number; rows: number; spacingX: number; spacingY: number },
  stage: { width: number; height: number },
  zoom: number,
  pan: { x: number; y: number },
): Rect | null {
  const { width: w, height: h } = stage
  if (!w || !h || !frame.cols || !frame.rows) return null
  const physicalW = frame.cols * (frame.spacingX || 1)
  const physicalH = frame.rows * (frame.spacingY || 1)
  const padding = Math.min(42, Math.min(w, h) * 0.075)
  const fit = Math.min((w - padding * 2) / physicalW, (h - padding * 2) / physicalH) * zoom
  const dstW = physicalW * fit
  const dstH = physicalH * fit
  return { x: (w - dstW) / 2 + pan.x, y: (h - dstH) / 2 + pan.y, width: dstW, height: dstH }
}

/** Stage coordinates -> relative image position (0..1) or null outside the image. */
export function toImagePoint(rect: Rect | null, x: number, y: number): { x: number; y: number } | null {
  if (!rect || !rect.width || !rect.height) return null
  const px = (x - rect.x) / rect.width
  const py = (y - rect.y) / rect.height
  return px >= 0 && px <= 1 && py >= 0 && py <= 1 ? { x: px, y: py } : null
}

export const clampZoom = (zoom: number) => Math.min(8, Math.max(0.125, zoom))

// --- presets ---------------------------------------------------------------------------------------
export interface WindowPresetOption {
  id: string
  /** i18n key (imaging namespace) or literal label */
  labelKey?: string
  label?: string
  kind: 'default' | 'dicom' | 'auto' | 'full' | 'ct'
  center?: number
  width?: number
}

/** Classic CT display windows (display settings, not medical thresholds). */
export const CT_PRESETS: WindowPresetOption[] = [
  { id: 'ct-brain', labelKey: 'presets.ctBrain', kind: 'ct', center: 40, width: 80 },
  { id: 'ct-soft', labelKey: 'presets.ctSoft', kind: 'ct', center: 40, width: 400 },
  { id: 'ct-lung', labelKey: 'presets.ctLung', kind: 'ct', center: -600, width: 1500 },
  { id: 'ct-bone', labelKey: 'presets.ctBone', kind: 'ct', center: 400, width: 1800 },
]

export function windowPresets(
  series: { modality: string; windows: Array<{ center: number; width: number; explanation?: string }> } | null,
): WindowPresetOption[] {
  const out: WindowPresetOption[] = [{ id: 'default', labelKey: 'presets.default', kind: 'default' }]
  for (const [index, w] of (series?.windows ?? []).entries()) {
    out.push({
      id: `dicom-${index}`,
      label: w.explanation ? w.explanation : undefined,
      labelKey: w.explanation ? undefined : 'presets.dicom',
      kind: 'dicom',
      center: w.center,
      width: w.width,
    })
  }
  out.push({ id: 'auto', labelKey: 'presets.auto', kind: 'auto' }, { id: 'full', labelKey: 'presets.full', kind: 'full' })
  if ((series?.modality ?? '').toUpperCase() === 'CT') out.push(...CT_PRESETS)
  return out
}

// --- initial series (DICOM-Viewer startingSeries) ----------------------------------------------------
const LOCALIZER = /locali|scout|survey|pilot|übersicht/i

/** Grayscale stacks first; color series (3D renderings, screenshots) only when there is nothing else. */
export function startingSeries<T extends { label: string; orientation: string; frameCount: number; color?: boolean }>(
  series: T[],
): T | undefined {
  const gray = series.filter((s) => !s.color)
  const list = gray.length ? gray : series
  return (
    list.find((s) => /flair/i.test(s.label) && (s.orientation === 'axial' || /tra|axi|trans/i.test(s.label)) && s.frameCount > 1) ??
    list.find((s) => /flair|t2/i.test(s.label) && !LOCALIZER.test(s.label) && s.frameCount > 1) ??
    list.find((s) => s.frameCount > 1 && !LOCALIZER.test(s.label)) ??
    list[0]
  )
}
