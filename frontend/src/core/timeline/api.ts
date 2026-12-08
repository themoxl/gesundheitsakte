/** Timeline data: overview (years/modules) and year-wise range loading for person and family view. */
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { api, unwrap, type Schemas } from '@/core/api'

export type TimelineEvent = Schemas['TimelineEvent']
export type TimelineOverview = Schemas['TimelineOverview']
export type TimelineMode = 'person' | 'family'

export interface RangeParam {
  start: string
  /** exclusive; `null` = open end (newest page) */
  end: string | null
}

export const timelineKeys = {
  all: ['timeline'] as const,
  events: (mode: TimelineMode, personId: string | null) => ['timeline', 'events', mode, personId] as const,
  overview: (mode: TimelineMode, personId: string | null) => ['timeline', 'overview', mode, personId] as const,
}

/** `date` minus `years` calendar years (same day/time). */
export function yearsBefore(date: Date, years: number): Date {
  const copy = new Date(date.getTime())
  copy.setFullYear(copy.getFullYear() - years)
  return copy
}

/** Start of a calendar year in local time. */
export function yearStart(year: number): Date {
  return new Date(year, 0, 1, 0, 0, 0, 0)
}

/** Defensive read of the overview (the fake API and old servers may answer another shape). */
export function normalizeOverview(data: unknown): TimelineOverview {
  const raw = (data ?? {}) as Partial<TimelineOverview>
  return {
    total: typeof raw.total === 'number' ? raw.total : 0,
    years: Array.isArray(raw.years) ? raw.years : [],
    modules: Array.isArray(raw.modules) ? raw.modules : [],
    first: typeof raw.first === 'string' ? raw.first : null,
    last: typeof raw.last === 'string' ? raw.last : null,
  }
}

export function useTimelineOverview(mode: TimelineMode, personId: string | null) {
  return useQuery({
    queryKey: timelineKeys.overview(mode, personId),
    queryFn: async () =>
      normalizeOverview(
        await unwrap(
          api.GET('/api/v1/timeline/overview', { params: { query: mode === 'person' ? { person_id: personId } : {} } }),
        ),
      ),
    enabled: mode === 'family' || personId !== null,
  })
}

async function fetchRange(mode: TimelineMode, personId: string | null, range: RangeParam): Promise<TimelineEvent[]> {
  const query = { start: range.start, end: range.end ?? undefined, limit: 5000 }
  const page =
    mode === 'person'
      ? await unwrap(api.GET('/api/v1/timeline', { params: { query: { ...query, person_id: personId! } } }))
      : await unwrap(api.GET('/api/v1/timeline/family', { params: { query } }))
  return Array.isArray(page?.items) ? page.items : []
}

/**
 * Pages of one year each, newest first: `[now − 1 y, ∞)`, then `[now − 2 y, now − 1 y)` …
 * `jumpTo(year)` makes the next page reach back to the start of that year in one request.
 * No more pages once the loaded range reaches `first` (oldest event from the overview).
 */
export function useTimelineEvents(mode: TimelineMode, personId: string | null, first: string | null) {
  const target = useRef<Date | null>(null)
  const firstRef = useRef(first)
  firstRef.current = first
  const query = useInfiniteQuery({
    queryKey: timelineKeys.events(mode, personId),
    enabled: mode === 'family' || personId !== null,
    initialPageParam: { start: yearsBefore(new Date(), 1).toISOString(), end: null } as RangeParam,
    queryFn: async ({ pageParam }) => ({ range: pageParam, items: await fetchRange(mode, personId, pageParam) }),
    getNextPageParam: (last) => {
      const start = new Date(last.range.start)
      const oldest = firstRef.current ? new Date(firstRef.current) : null
      if (oldest && start <= oldest) return undefined
      if (!oldest && last.items.length === 0 && last.range.end !== null) return undefined
      let next = yearsBefore(start, 1)
      if (target.current && target.current < next) next = target.current
      return { start: next.toISOString(), end: last.range.start } satisfies RangeParam
    },
  })
  const pages = query.data?.pages ?? []
  const loadedFrom = pages.length > 0 ? pages[pages.length - 1].range.start : null
  return {
    ...query,
    events: pages.flatMap((p) => p.items),
    loadedFrom,
    /** Load back to the start of `year` (one request). */
    jumpTo: (year: number) => {
      target.current = yearStart(year)
    },
  }
}
