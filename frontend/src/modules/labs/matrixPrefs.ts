/**
 * Matrix view preferences per browser in localStorage `gesundheitsakte.labs.matrix.v1`
 * = {collapsed, onlyAbnormal, showRef, density}. Unknown or broken values fall back to the defaults;
 * without storage the choice lasts until reload.
 */
export type MatrixDensity = 'compact' | 'comfort'

export interface MatrixPrefs {
  /** Collapsed panel ids (catalog panels, `derived`, `unmapped`). */
  collapsed: string[]
  onlyAbnormal: boolean
  /** Narrow reference column next to the parameter name. */
  showRef: boolean
  density: MatrixDensity
}

export const MATRIX_PREFS_KEY = 'gesundheitsakte.labs.matrix.v1'
const MAX_COLLAPSED = 100
export const DEFAULT_MATRIX_PREFS: MatrixPrefs = { collapsed: [], onlyAbnormal: false, showRef: false, density: 'compact' }

export function readMatrixPrefs(): MatrixPrefs {
  try {
    const raw = window.localStorage.getItem(MATRIX_PREFS_KEY)
    if (!raw) return { ...DEFAULT_MATRIX_PREFS }
    const data = JSON.parse(raw) as Record<string, unknown> | null
    if (!data || typeof data !== 'object') return { ...DEFAULT_MATRIX_PREFS }
    return {
      collapsed: Array.isArray(data.collapsed)
        ? data.collapsed.filter((id): id is string => typeof id === 'string').slice(0, MAX_COLLAPSED)
        : [],
      onlyAbnormal: typeof data.onlyAbnormal === 'boolean' ? data.onlyAbnormal : DEFAULT_MATRIX_PREFS.onlyAbnormal,
      showRef: typeof data.showRef === 'boolean' ? data.showRef : DEFAULT_MATRIX_PREFS.showRef,
      density: data.density === 'comfort' ? 'comfort' : 'compact',
    }
  } catch {
    return { ...DEFAULT_MATRIX_PREFS }
  }
}

export function writeMatrixPrefs(prefs: MatrixPrefs): void {
  try {
    window.localStorage.setItem(MATRIX_PREFS_KEY, JSON.stringify({ ...prefs, collapsed: prefs.collapsed.slice(0, MAX_COLLAPSED) }))
  } catch {
    /* no storage */
  }
}
