/**
 * Every module route publishes its context (docs/thea.md §8):
 *
 *   useTheaContext({ module: 'labs', screen: 'trend', personId,
 *                    entities: [{ type: 'observation_code', id: 'hba1c', label: 'HbA1c' }],
 *                    viewText: 'Labor › Verlauf › HbA1c' })
 *
 * The last mounted context wins; unmount removes it. Changes are debounced (300 ms) and deep-compared.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useRef } from 'react'
import { api, unwrap } from '@/core/api'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaOptional } from './TheaRoot'
import type { TheaContextBody, TheaContextInput } from './types'

export const DEBOUNCE_MS = 300

function stableKey(ctx: TheaContextInput): string {
  return JSON.stringify({
    module: ctx.module,
    screen: ctx.screen,
    personId: ctx.personId ?? null,
    entities: (ctx.entities ?? []).map((e) => [e.type, e.id, e.label ?? '']),
    selection: ctx.selection ? [ctx.selection.type, ctx.selection.id, ctx.selection.label ?? ''] : null,
    range: ctx.range ?? null,
    field: ctx.field ?? null,
    viewText: ctx.viewText ?? '',
  })
}

export function useTheaContext(ctx: TheaContextInput): void {
  const root = useTheaOptional()
  const id = useId()
  const key = stableKey(ctx)
  const latest = useRef(ctx)
  latest.current = ctx
  const publish = root?.publish
  const unpublish = root?.unpublish

  useEffect(() => {
    if (!publish) return
    const timer = window.setTimeout(() => publish(id, latest.current), DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [key, id, publish])

  useEffect(() => {
    if (!unpublish) return
    return () => unpublish(id)
  }, [id, unpublish])
}

export function toContextBody(ctx: TheaContextInput): TheaContextBody {
  return {
    module: ctx.module,
    screen: ctx.screen,
    personId: ctx.personId ?? null,
    entities: (ctx.entities ?? []).map((e) => ({ type: e.type, id: e.id, label: e.label ?? '' })),
    selection: ctx.selection ? { type: ctx.selection.type, id: ctx.selection.id, label: ctx.selection.label ?? '' } : null,
    range: ctx.range ? { from: ctx.range.from ?? null, to: ctx.range.to ?? null } : null,
    field: ctx.field ? { name: ctx.field.name, label: ctx.field.label ?? '', captureId: ctx.field.captureId ?? null } : null,
    viewText: ctx.viewText ?? '',
  }
}

/** Rule (+ AI) statements for the current context. Query key per thea.md §8; mutations invalidate ['thea'].
 *  `options.enabled: false` pauses the query (Thea switched off). */
export function useTheaStatements(options?: { enabled?: boolean }) {
  const root = useTheaOptional()
  const { persons } = useActivePerson()
  const ctx = root?.context ?? null
  const dataVersion = ctx?.personId ? persons.find((p) => p.id === ctx.personId)?.dataVersion ?? 0 : 0
  const ids = (ctx?.entities ?? []).map((e) => `${e.type}:${e.id}`).join(',')
  return useQuery({
    queryKey: ['thea', 'statements', ctx?.personId ?? null, ctx?.module, ctx?.screen, ids, ctx?.selection?.id ?? null, ctx?.field?.name ?? null, dataVersion],
    queryFn: () => unwrap(api.POST('/api/v1/thea/statements', { body: toContextBody(ctx!) })),
    enabled: ctx !== null && options?.enabled !== false,
    staleTime: 60_000,
    // AI statements run as a job: poll while queued/running (thea.md §6)
    refetchInterval: (query) => {
      const state = (query.state.data as { ai?: { state?: string } } | undefined)?.ai?.state
      return state === 'queued' || state === 'running' ? 1500 : false
    },
  })
}
