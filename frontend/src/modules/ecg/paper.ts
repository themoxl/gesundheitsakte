/**
 * ECG paper geometry (pure helpers, tested): 25 mm/s and 10 mm/mV on a 1 mm / 5 mm grid, decimation that keeps
 * peaks (min/max per bucket) and gaps (null = no signal), lead band heights and time formatting.
 */

export const SPEED_MM_S = 25
export const GAIN_MM_MV = 10
export const ZOOM_STEPS = [1.5, 2, 3, 4, 6, 8, 12] as const // screen px per paper mm
export const DEFAULT_ZOOM = 4

export type Sample = number | null

export const msToMm = (ms: number) => (ms / 1000) * SPEED_MM_S
export const mmToMs = (mm: number) => (mm / SPEED_MM_S) * 1000

export interface Band {
  lead: string
  top: number // mm from the top of the strip
  height: number // mm
  zero: number // mm from the top of the strip where 0 mV lies
}

/** One band per lead, tall enough for its amplitude (at least ±1.25 mV, rounded to 5 mm). */
export function bands(leads: Record<string, Sample[]>, names: string[] = Object.keys(leads)): Band[] {
  let top = 0
  return names.map((lead) => {
    let hi = 0.75
    let lo = -0.5
    for (const v of leads[lead] ?? []) {
      if (v === null || !Number.isFinite(v)) continue
      if (v > hi) hi = v
      if (v < lo) lo = v
    }
    const upper = Math.ceil(((hi + 0.5) * GAIN_MM_MV) / 5) * 5
    const lower = Math.ceil(((-lo + 0.5) * GAIN_MM_MV) / 5) * 5
    const band = { lead, top, height: upper + lower, zero: top + upper }
    top += band.height
    return band
  })
}

/**
 * SVG path in paper mm for one lead: gaps start a new subpath; with more than two samples per bucket the
 * bucket's first, min, max and last sample are kept (peaks survive any zoom level).
 */
export function tracePath(timeMs: number[], values: Sample[], zero: number, bucketMs: number, fromMs = -Infinity, toMs = Infinity): string {
  const parts: string[] = []
  let open = false
  const push = (t: number, v: number) => {
    const x = msToMm(t).toFixed(3)
    const y = (zero - v * GAIN_MM_MV).toFixed(3)
    parts.push(`${open ? 'L' : 'M'}${x} ${y}`)
    open = true
  }
  let bucket: Array<[number, number]> = []
  let bucketStart = Number.NaN
  const flush = () => {
    if (!bucket.length) return
    if (bucket.length <= 3) {
      for (const [t, v] of bucket) push(t, v)
    } else {
      let min = bucket[0]
      let max = bucket[0]
      for (const point of bucket) {
        if (point[1] < min[1]) min = point
        if (point[1] > max[1]) max = point
      }
      const keep = [bucket[0], min, max, bucket[bucket.length - 1]].sort((a, b) => a[0] - b[0])
      let last: [number, number] | null = null
      for (const point of keep) {
        if (point !== last) push(point[0], point[1])
        last = point
      }
    }
    bucket = []
  }
  for (let i = 0; i < timeMs.length; i++) {
    const t = timeMs[i]
    if (t < fromMs || t > toMs) continue
    const v = values[i]
    if (v === null || v === undefined || !Number.isFinite(v)) {
      flush()
      open = false
      bucketStart = Number.NaN
      continue
    }
    if (Number.isNaN(bucketStart) || t - bucketStart >= bucketMs) {
      flush()
      bucketStart = t
    }
    bucket.push([t, v])
  }
  flush()
  return parts.join('')
}

/** Seconds with one decimal in the UI locale's style ("2,5 s" / "2.5 s"). */
export function formatSeconds(ms: number, locale: string): string {
  return `${new Intl.NumberFormat(locale, { maximumFractionDigits: 1, minimumFractionDigits: ms % 1000 === 0 ? 0 : 1 }).format(ms / 1000)} s`
}

/** Clamp a selected window to the trace and to at most `maxMs`. */
export function clampWindow(from: number, to: number, duration: number, maxMs: number): { fromMs: number; toMs: number } {
  let a = Math.max(0, Math.min(from, to))
  let b = Math.min(duration, Math.max(from, to))
  if (b - a > maxMs) b = a + maxMs
  if (b <= a) {
    a = Math.max(0, Math.min(a, duration - 1))
    b = Math.min(duration, a + Math.min(maxMs, 4000))
  }
  return { fromMs: Math.round(a), toMs: Math.round(b) }
}
