/** Notes: types, query keys and pure helpers (tag rules mirror the backend `normalize_tags`). */
import type { TFunction } from 'i18next'
import type { Schemas } from '@/core/api'
import type { Tone } from '@/core/ui'

export type NoteRead = Schemas['NoteRead']
export type NoteLevel = NoteRead['level']

export const NOTE_LEVELS: NoteLevel[] = ['info', 'interesting', 'flagged']
export const MAX_TAGS = 12
export const MAX_TAG_LENGTH = 40

export const notesKeys = {
  all: ['notes'] as const,
  target: (targetType: string, targetId: string) => ['notes', targetType, targetId] as const,
  page: (filters: Record<string, unknown>) => ['notes', 'page', filters] as const,
  counts: (personId: string | null) => ['notes', 'counts', personId] as const,
  tags: (personId: string | null) => ['notes', 'tags', personId] as const,
}

/** Badge tone per level: never `danger` (design.md – no alarm colours for notes). */
export function levelTone(level: NoteLevel): Tone {
  return level === 'flagged' ? 'warn' : level === 'interesting' ? 'accent' : 'neutral'
}

export type TagError = 'tooLong' | 'tooMany' | 'invalid'

/** "a, B ,a" -> ["a", "B"]; same rules as the backend: ≤ 12 tags, ≤ 40 chars, no control characters. */
export function parseTags(input: string): { tags: string[]; error: TagError | null } {
  const tags: string[] = []
  const seen = new Set<string>()
  for (const raw of input.split(',')) {
    const tag = raw.normalize('NFC').trim()
    if (!tag) continue
    if ([...tag].length > MAX_TAG_LENGTH) return { tags: [], error: 'tooLong' }
    // control characters are rejected like in the backend
    if (/[\u0000-\u001f\u007f]/u.test(tag)) return { tags: [], error: 'invalid' }
    const key = tag.toLocaleLowerCase()
    if (!seen.has(key)) {
      seen.add(key)
      tags.push(tag)
    }
  }
  if (tags.length > MAX_TAGS) return { tags: [], error: 'tooMany' }
  return { tags, error: null }
}

const percent = (value: unknown): string | null =>
  typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value <= 1 ? value * 100 : value)} %` : null

/** Short human label for an anchor (`{page: 3}` -> "Seite 3", `{slice, x, y}` -> "Schicht 12 · 40 % / 60 %"). */
export function anchorLabel(anchor: Record<string, unknown> | null | undefined, t: TFunction): string | null {
  if (!anchor || typeof anchor !== 'object') return null
  const keys = Object.keys(anchor)
  if (keys.length === 0) return null
  const parts: string[] = []
  const page = anchor.page ?? anchor.pageNo ?? anchor.page_no
  if (typeof page === 'number' || typeof page === 'string') parts.push(t('notes:anchor.page', { page }))
  const slice = anchor.slice ?? anchor.frame
  if (typeof slice === 'number' || typeof slice === 'string') parts.push(t('notes:anchor.slice', { slice }))
  const x = percent(anchor.x)
  const y = percent(anchor.y)
  if (x && y) parts.push(`${x} / ${y}`)
  if (parts.length > 0) return parts.join(' · ')
  return keys
    .slice(0, 3)
    .map((key) => {
      const value = anchor[key]
      const text = typeof value === 'object' && value !== null ? '…' : String(value)
      return `${key}: ${text.length > 24 ? `${text.slice(0, 24)}…` : text}`
    })
    .join(' · ')
}

/** The conflicting server version from a 409 `version_conflict` error (`detail.current`). */
export function conflictCurrent(error: unknown): NoteRead | null {
  const detail = (error as { status?: number; code?: string; detail?: Record<string, unknown> } | null) ?? null
  if (!detail || detail.status !== 409 || detail.code !== 'version_conflict') return null
  const current = detail.detail?.current
  return current && typeof current === 'object' ? (current as NoteRead) : null
}
