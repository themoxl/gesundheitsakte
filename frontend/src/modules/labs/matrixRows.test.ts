import { describe, expect, it } from 'vitest'
import type { MatrixRow } from './api'
import { groupRows, hasOut, rowMatcher, UNMAPPED_PANEL } from './matrixRows'
import { cell } from './testData'

function row(key: string, panel: string, name: string, extra: Partial<MatrixRow> = {}): MatrixRow {
  return {
    key, kind: 'code', code: key, name, names: { de: name, en: name }, panel, unit: 'g/dL', decimals: 1, sortOrder: 1,
    cells: [cell('2026-03-12', 1)], ...extra,
  }
}

const labels: Record<string, string> = { elektrophorese: 'Eiweiß & Elektrophorese', leber: 'Leber & Galle' }
const label = (panel: string) => labels[panel] ?? panel

describe('matrix rows', () => {
  it('keeps the server order and puts rows without catalog code last', () => {
    const rows = [row('a', 'leber', 'A'), row('raw:x', UNMAPPED_PANEL, 'X', { kind: 'unmapped', code: null }), row('b', 'derived', 'B')]
    expect(groupRows(rows).map(([panel, items]) => [panel, items.map((r) => r.key)])).toEqual([
      ['leber', ['a']],
      ['derived', ['b']],
      [UNMAPPED_PANEL, ['raw:x']],
    ])
  })

  it('matches names, codes and group labels ignoring case, diacritics and ß', () => {
    const protein = row('total_protein', 'elektrophorese', 'Gesamteiweiß', { names: { de: 'Gesamteiweiß', en: 'Total protein' } })
    const ggt = row('ggt', 'leber', 'Gamma-GT')
    const match = (query: string) => {
      const matches = rowMatcher(query, label)
      return matches ? [protein, ggt].filter(matches).map((r) => r.key) : null
    }
    expect(match('  ')).toBeNull()
    expect(match('EIWEISS')).toEqual(['total_protein'])
    expect(match('total prot')).toEqual(['total_protein'])
    expect(match('galle')).toEqual(['ggt'])
    expect(match('gamma leber')).toEqual(['ggt'])
    expect(match('gamma niere')).toEqual([])
  })

  it('knows rows with flagged values', () => {
    expect(hasOut(row('a', 'leber', 'A'))).toBe(false)
    expect(hasOut(row('a', 'leber', 'A', { cells: [cell('2026-03-12', 9, { out: 'H' })] }))).toBe(true)
  })
})
