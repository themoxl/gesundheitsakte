/** Pure helpers of the lab matrix: grouping by panel and the parameter text filter. */
import type { MatrixRow } from './api'
import { searchKey } from './units'

/** Rows without a catalog code (raw names only); always the last group. */
export const UNMAPPED_PANEL = 'unmapped'

/** Groups in row order (the server sorts by panel); rows without a catalog code always last. */
export function groupRows(rows: MatrixRow[]): [string, MatrixRow[]][] {
  const groups = new Map<string, MatrixRow[]>()
  for (const row of rows) {
    const group = groups.get(row.panel)
    if (group) group.push(row)
    else groups.set(row.panel, [row])
  }
  const ordered = [...groups].filter(([panel]) => panel !== UNMAPPED_PANEL)
  const unmapped = groups.get(UNMAPPED_PANEL)
  return unmapped ? [...ordered, [UNMAPPED_PANEL, unmapped]] : ordered
}

/**
 * Text filter: every word of the query must occur in the parameter name (any language), the code or the group
 * label (``leber`` shows the whole liver group). Case, diacritics and ``ß``/``ss`` are ignored.
 */
export function rowMatcher(query: string, panelLabel: (panel: string) => string): ((row: MatrixRow) => boolean) | null {
  const words = searchKey(query).split(/\s+/).filter(Boolean)
  if (words.length === 0) return null
  return (row) => {
    const haystack = searchKey([row.name, ...Object.values(row.names), row.code ?? '', panelLabel(row.panel)].join(' '))
    return words.every((word) => haystack.includes(word))
  }
}

export const hasOut = (row: MatrixRow) => row.cells.some((cell) => cell.out)
