/** Links API helpers (GET /api/v1/links/items, POST /api/v1/links, DELETE /api/v1/links/{id}). */
import { useQuery } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api, ApiError, errorMessage, unwrap, type Schemas } from '@/core/api'

export type LinkedItem = Schemas['LinkedItem']
export type LinkRead = Schemas['LinkRead']

export interface EntityKey {
  type: string
  id: string
}

export const linksKeys = {
  all: ['links'] as const,
  item: (type: string, id: string) => ['links', type, id] as const,
}

/** Common relation verbs offered in the dialog (the backend accepts any snake_case verb). */
export const RELATIONS = ['related', 'source', 'evidence', 'follow_up'] as const

export function useLinkedItems(type: string, id: string) {
  return useQuery({
    queryKey: linksKeys.item(type, id),
    queryFn: () => unwrap(api.GET('/api/v1/links/items', { params: { query: { type, id } } })),
    enabled: Boolean(type && id),
  })
}

export function createLink(body: { fromType: string; fromId: string; toType: string; toId: string; relation: string }) {
  return unwrap(api.POST('/api/v1/links', { body }))
}

export function deleteLink(linkId: string) {
  return unwrap(api.DELETE('/api/v1/links/{link_id}', { params: { path: { link_id: linkId } } }))
}

/** Error text: `links:errors.<code>` first, then the common translation. */
export function linkErrorMessage(error: unknown, t: TFunction): string {
  const fallback = errorMessage(error, t)
  if (error instanceof ApiError) return t(`links:errors.${error.code}`, { defaultValue: fallback })
  return fallback
}

export const relationLabel = (t: TFunction, relation: string) => t(`links:relations.${relation}`, { defaultValue: relation })
export const typeLabel = (t: TFunction, type: string) => t(`links:types.${type}`, { defaultValue: type })
export const moduleLabel = (t: TFunction, module: string) => t(`links:modules.${module}`, { defaultValue: module })
