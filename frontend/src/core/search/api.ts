/** Search helpers: live query hook (debounced), grouping by module, query-term highlighting. */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, unwrap, type Schemas } from '@/core/api'

export type SearchHit = Schemas['SearchHit']

export interface HitGroup {
  module: string
  hits: SearchHit[]
}

export const searchKeys = {
  all: ['search'] as const,
  query: (q: string, personId: string | null, limit: number) => ['search', q, personId, limit] as const,
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return debounced
}

/** GET /api/v1/search for queries of at least 2 characters. */
export function useSearch(q: string, personId: string | null, limit = 100) {
  const query = q.trim()
  return useQuery({
    queryKey: searchKeys.query(query, personId, limit),
    queryFn: () => unwrap(api.GET('/api/v1/search', { params: { query: { q: query, person_id: personId ?? undefined, limit } } })),
    enabled: query.length >= 2,
    staleTime: 15_000,
    placeholderData: (previous) => previous,
  })
}

export function hitsOf(data: { items?: SearchHit[] } | undefined): SearchHit[] {
  return Array.isArray(data?.items) ? data.items : []
}

/** Groups in order of their best hit (hits arrive sorted by score). */
export function groupHits(hits: SearchHit[]): HitGroup[] {
  const groups = new Map<string, SearchHit[]>()
  for (const hit of hits) {
    const list = groups.get(hit.module)
    if (list) list.push(hit)
    else groups.set(hit.module, [hit])
  }
  return [...groups.entries()].map(([module, list]) => ({ module, hits: list }))
}

export const hitKey = (hit: SearchHit) => `${hit.module}:${hit.type}:${hit.id}`

/** Lowercase, diacritics removed (ä -> a), like the FTS5 tokenizer `remove_diacritics`. */
function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

/** Words of the query (letters/digits), folded. */
export function queryTerms(q: string): string[] {
  return [...new Set((fold(q).match(/[\p{L}\p{N}]+/gu) ?? []).filter(Boolean))]
}

export interface TextPart {
  text: string
  match: boolean
}

/**
 * Splits `text` into parts where query words match at the start of a word (prefix, case- and diacritic-
 * insensitive) - the same matching the server's full-text search uses.
 */
export function highlightParts(text: string, terms: string[]): TextPart[] {
  if (!text || terms.length === 0) return [{ text, match: false }]
  // folded string with a map back to the original index
  let folded = ''
  const origin: number[] = []
  for (let i = 0; i < text.length; i++) {
    const piece = fold(text[i])
    for (let k = 0; k < piece.length; k++) {
      folded += piece[k]
      origin.push(i)
    }
  }
  const marks = new Array<boolean>(text.length).fill(false)
  const isWord = (ch: string | undefined) => !!ch && /[\p{L}\p{N}]/u.test(ch)
  for (const term of terms) {
    let from = 0
    while (from <= folded.length - term.length) {
      const at = folded.indexOf(term, from)
      if (at < 0) break
      if (!isWord(folded[at - 1])) {
        const start = origin[at]
        const end = origin[at + term.length - 1]
        for (let i = start; i <= end; i++) marks[i] = true
      }
      from = at + 1
    }
  }
  const parts: TextPart[] = []
  for (let i = 0; i < text.length; i++) {
    const last = parts[parts.length - 1]
    if (last && last.match === marks[i]) last.text += text[i]
    else parts.push({ text: text[i], match: marks[i] })
  }
  return parts
}
