/**
 * Thea preferences per device: localStorage `gesundheitsakte.thea.v1` (thea.md §8 "Vorlieben").
 * Unknown values fall back to defaults; without storage the choice lasts until reload.
 */
import { isConcept, isPalette, type TheaConcept, type TheaPalette } from './palettes'

export interface TheaPoint {
  x: number
  y: number
}

export interface TheaPrefs {
  concept: TheaConcept
  palette: TheaPalette
  motion: boolean
  layout: 'dock' | 'float'
  open: boolean
  /** Thea hidden via the top bar: neither pill nor window float over the page (`open` is kept) */
  hidden: boolean
  dockWidth: number
  /** Top-left corner of the floating window; `null` = bottom right */
  position: TheaPoint | null
  /** Position of the collapsed pill; `null` = bottom right */
  pillPosition: TheaPoint | null
}

export const PREFS_KEY = 'gesundheitsakte.thea.v1'
export const DOCK_DEFAULT = 420
export const DOCK_MIN = 340

export function defaultPrefs(): TheaPrefs {
  const wide = typeof window !== 'undefined' && window.innerWidth >= 1200
  const reduced = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  return {
    concept: 'prisma',
    palette: 'daemmerung',
    motion: !reduced,
    layout: 'dock',
    open: wide,
    hidden: false,
    dockWidth: DOCK_DEFAULT,
    position: null,
    pillPosition: null,
  }
}

function point(value: unknown): TheaPoint | null {
  if (!value || typeof value !== 'object') return null
  const { x, y } = value as { x?: unknown; y?: unknown }
  return typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y) ? { x, y } : null
}

export function loadPrefs(): TheaPrefs {
  const defaults = defaultPrefs()
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) ?? '{}') as Partial<Record<keyof TheaPrefs, unknown>> | null
    if (!raw || typeof raw !== 'object') return defaults
    return {
      concept: isConcept(raw.concept) ? raw.concept : defaults.concept,
      palette: isPalette(raw.palette) ? raw.palette : defaults.palette,
      motion: typeof raw.motion === 'boolean' ? raw.motion : defaults.motion,
      layout: raw.layout === 'float' ? 'float' : 'dock',
      open: typeof raw.open === 'boolean' ? raw.open : defaults.open,
      hidden: raw.hidden === true,
      dockWidth:
        typeof raw.dockWidth === 'number' && Number.isFinite(raw.dockWidth) && raw.dockWidth >= DOCK_MIN ? raw.dockWidth : defaults.dockWidth,
      position: point(raw.position),
      pillPosition: point(raw.pillPosition),
    }
  } catch {
    return defaults
  }
}

export function savePrefs(prefs: TheaPrefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs))
  } catch {
    /* storage blocked: valid until reload */
  }
}
