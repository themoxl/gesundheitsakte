/**
 * Search highlighting for extracted document text: case- and accent-insensitive (like the FTS5 index with
 * `remove_diacritics`), every word of the query is matched on its own, overlapping ranges are merged.
 */

export interface MatchRange {
  start: number
  end: number
}

export interface Segment {
  text: string
  mark: boolean
}

/** Folded (lowercase, no combining marks) text plus, per folded character, the index in the original. */
export function foldWithMap(text: string): { folded: string; map: number[] } {
  let folded = ''
  const map: number[] = []
  for (let index = 0; index < text.length; index++) {
    const piece = text[index].normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
    for (const char of piece) {
      folded += char
      map.push(index)
    }
  }
  return { folded, map }
}

export function queryTerms(query: string): string[] {
  const words = query.match(/[\p{L}\p{N}]+/gu) ?? []
  const terms = words.map((w) => foldWithMap(w).folded).filter((w) => w.length >= 2)
  return [...new Set(terms)]
}

export function findMatches(text: string, terms: string[]): MatchRange[] {
  if (!text || terms.length === 0) return []
  const { folded, map } = foldWithMap(text)
  const ranges: MatchRange[] = []
  for (const term of terms) {
    let from = 0
    while (from <= folded.length - term.length) {
      const at = folded.indexOf(term, from)
      if (at < 0) break
      ranges.push({ start: map[at], end: map[at + term.length - 1] + 1 })
      from = at + term.length
    }
  }
  ranges.sort((a, b) => a.start - b.start || b.end - a.end)
  const merged: MatchRange[] = []
  for (const range of ranges) {
    const last = merged[merged.length - 1]
    if (last && range.start <= last.end) last.end = Math.max(last.end, range.end)
    else merged.push({ ...range })
  }
  return merged
}

export function splitHighlights(text: string, ranges: MatchRange[]): Segment[] {
  if (ranges.length === 0) return [{ text, mark: false }]
  const out: Segment[] = []
  let cursor = 0
  for (const range of ranges) {
    if (range.start > cursor) out.push({ text: text.slice(cursor, range.start), mark: false })
    out.push({ text: text.slice(range.start, range.end), mark: true })
    cursor = range.end
  }
  if (cursor < text.length) out.push({ text: text.slice(cursor), mark: false })
  return out
}
