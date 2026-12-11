import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, unwrap, type Schemas } from '@/core/api'

export const BODY_SIDES = ['left', 'right', 'bilateral'] as const
export type BodyAssignment = Schemas['BodyAssignment-Output']
export type BodySide = NonNullable<BodyAssignment['side']>
export type BodyRegion = Schemas['BodyRegionCount']
export type BodyOverview = Schemas['BodyOverview']

export interface BodyReference {
  refType: string
  refId: string
}

export const bodyKeys = { all: ['body'] as const, overview: ['body', 'overview'] as const, assignments: ['body', 'assignments'] as const }
const assignmentsKey = ({ refType, refId }: BodyReference) => [...bodyKeys.assignments, refType, refId] as const
const referenceParams = ({ refType, refId }: BodyReference) => ({ query: { ref_type: refType, ref_id: refId } })

/** Kinds of record whose lists can be narrowed to a body part (`BodyFilter.tsx`). */
export const BODY_REF_TYPES = ['condition', 'procedure', 'imaging_study', 'document'] as const
export type BodyRefType = (typeof BODY_REF_TYPES)[number]

/** What the record holds per body part; with `refType` only the records of that kind are counted. */
export function useBodyOverview(personId: string | null, enabled = true, refType?: BodyRefType) {
  const { i18n } = useTranslation()
  return useQuery({
    queryKey: [...bodyKeys.overview, personId, i18n.language, ...(refType ? [refType] : [])],
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/body/overview', { params: { query: { person_id: personId!, ref_type: refType } }, signal })),
    enabled: enabled && personId !== null,
    staleTime: 0,
  })
}

/** A body filter as the server takes it: one or several areas (also a region or an area group), or a system. */
export interface BodyQuery {
  area?: string
  system?: string
  side?: BodySide
}

export type BodyMeasurementGroup = Schemas['BodyMeasurementGroup']
export type BodyMeasurement = Schemas['BodyMeasurement']

/**
 * Lab values (by panel) and vital signs (by organ system) that belong to a body filter. Measurements have no
 * side, and the entries without a body assignment have none at all.
 */
export function useBodyMeasurements(personId: string | null, filter: BodyQuery | null) {
  const { i18n } = useTranslation()
  const area = filter?.area
  const system = filter?.system
  return useQuery({
    queryKey: [...bodyKeys.all, 'measurements', personId, area, system, i18n.language],
    queryFn: async ({ signal }) => {
      const groups = await unwrap(api.GET('/api/v1/body/measurements', { params: { query: { person_id: personId!, body_area: area, body_system: system } }, signal }))
      return Array.isArray(groups) ? groups : []
    },
    enabled: personId !== null && filter !== null && area !== 'unassigned',
    staleTime: 0,
  })
}

/** IDs of one person's records of one kind at a body part. While another body part loads, the old IDs stay. */
export function useBodyRefs(personId: string | null, refType: BodyRefType, filter: BodyQuery | null) {
  return useQuery({
    queryKey: [...bodyKeys.all, 'refs', personId, refType, filter],
    queryFn: async ({ signal }) => {
      const query = { person_id: personId!, ref_type: refType, body_area: filter?.area, body_system: filter?.system, body_side: filter?.side }
      const result = await unwrap(api.GET('/api/v1/body/refs', { params: { query }, signal }))
      return new Set(result?.ids ?? [])
    },
    enabled: personId !== null && filter !== null,
    placeholderData: keepPreviousData,
    staleTime: 0,
  })
}

export type BodyEntry = Schemas['TimelineEvent']
/** More entries than this for one body part are not listed on the body page; the timeline shows them all. */
export const BODY_ENTRIES_LIMIT = 200

/**
 * The entries of the record for a body filter (several areas separated by commas, a region, an area group such
 * as `ent`, `unassigned`, or an organ system), newest first. The key starts with `timeline`, so everything that
 * refreshes the timeline refreshes these lists too.
 */
export function useBodyEntries(personId: string | null, filter: { area?: string; system?: string; side?: BodySide } | null) {
  return useQuery({
    queryKey: ['timeline', 'body', personId, filter],
    queryFn: async ({ signal }) => {
      const query = { person_id: personId!, body_area: filter?.area, body_system: filter?.system, body_side: filter?.side, limit: BODY_ENTRIES_LIMIT }
      const page = await unwrap(api.GET('/api/v1/timeline', { params: { query }, signal }))
      return Array.isArray(page?.items) ? page.items : []
    },
    enabled: personId !== null && filter !== null,
    staleTime: 0,
  })
}

export function useBodyAssignments(reference: BodyReference, enabled = true) {
  return useQuery({
    queryKey: assignmentsKey(reference),
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/body/assignments', { params: referenceParams(reference), signal })),
    enabled,
    staleTime: 0,
  })
}

export function useSaveBodyAssignments(reference: BodyReference) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (assignments: BodyAssignment[] | null) => assignments === null
      ? unwrap(api.DELETE('/api/v1/body/assignments', { params: referenceParams(reference) }))
      : unwrap(api.PUT('/api/v1/body/assignments', { body: { ...reference, assignments } })),
    onSuccess: async (data) => {
      client.setQueryData(assignmentsKey(reference), data)
      await Promise.all([
        client.invalidateQueries({ queryKey: bodyKeys.all }),
        client.invalidateQueries({ queryKey: ['timeline'] }),
        client.invalidateQueries({ queryKey: ['thea'] }),
      ])
    },
  })
}

export function isBodySide(value: string | null): value is BodySide {
  return BODY_SIDES.some((side) => side === value)
}
