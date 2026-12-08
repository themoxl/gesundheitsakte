/**
 * Where a Thea reference opens in the app. The server fills `url` from the entity registry (every module's
 * EntityType); the switch below is the fallback for core types. Unknown types without `url` are not clickable.
 */
import type { TheaSource } from './types'

export function entityUrl(ref: { type: string; id: string; url?: string | null }): string | null {
  if (ref.url && ref.url.startsWith('/')) return ref.url
  const id = encodeURIComponent(ref.id)
  switch (ref.type) {
    case 'document':
      return `/documents/${id}`
    case 'document_page': {
      const cut = ref.id.lastIndexOf(':')
      if (cut <= 0) return null
      return `/documents/${encodeURIComponent(ref.id.slice(0, cut))}?page=${encodeURIComponent(ref.id.slice(cut + 1))}`
    }
    case 'capture':
      return `/capture/${id}`
    case 'capture_field': {
      const cut = ref.id.indexOf(':')
      return cut > 0 ? `/capture/${encodeURIComponent(ref.id.slice(0, cut))}` : null
    }
    case 'person':
      return '/persons'
    default:
      return null
  }
}

export function sourceUrl(source: TheaSource): string | null {
  return entityUrl(source.ref)
}

/** Chip text "Q1 · Laborbefund 12.03.2026 · S. 2" (thea.md §8 TheaQuelle). */
export function sourceLabel(source: TheaSource): string {
  return [source.id, source.ref.label, source.locator].filter(Boolean).join(' · ')
}
