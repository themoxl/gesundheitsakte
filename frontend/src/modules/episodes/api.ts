/** Data access of the episodes module (typed client generated from the backend OpenAPI schema). */
import type { QueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api, ApiError, errorMessage, unwrap, type Schemas } from '@/core/api'

export type Episode = Schemas['EpisodeRead']
export type EpisodeDetail = Schemas['EpisodeDetail']
export type Symptom = Schemas['SymptomRead']
export type Administration = Schemas['AdministrationRead']
export type Reading = Schemas['TemperatureReading']
export type SymptomCatalogItem = Schemas['SymptomCatalogItem']
export type TemperatureSite = NonNullable<Schemas['TemperatureCreate']['site']>

export const TEMPERATURE_SITES: TemperatureSite[] = ['ear', 'forehead', 'oral', 'axillary', 'rectal']

/** Query keys: first element = module id. Mutations also invalidate ['thea'] (thea.md §8). */
export const episodeKeys = {
  all: ['episodes'] as const,
  list: (personId: string) => ['episodes', 'list', personId] as const,
  active: (personId: string) => ['episodes', 'active', personId] as const,
  detail: (episodeId: string) => ['episodes', 'detail', episodeId] as const,
  catalog: ['episodes', 'symptom-catalog'] as const,
  administrations: (personId: string) => ['episodes', 'administrations', personId] as const,
}

export async function invalidateEpisodes(client: QueryClient): Promise<void> {
  await Promise.all([
    client.invalidateQueries({ queryKey: episodeKeys.all }),
    client.invalidateQueries({ queryKey: ['thea'] }),
    client.invalidateQueries({ queryKey: ['vitals'] }), // temperature readings are vital-sign observations
  ])
}

export const listEpisodes = (personId: string) =>
  unwrap(api.GET('/api/v1/episodes', { params: { query: { person_id: personId } } }))

/** Running episode or `null` (anything without an id – e.g. an empty stub response – counts as none). */
export async function getActiveEpisode(personId: string): Promise<Episode | null> {
  const data: unknown = await unwrap(api.GET('/api/v1/episodes/active', { params: { query: { person_id: personId } } }))
  return data && typeof data === 'object' && 'id' in data && 'stats' in data ? (data as Episode) : null
}

export const getEpisodeDetail = (episodeId: string) =>
  unwrap(api.GET('/api/v1/episodes/{episode_id}/detail', { params: { path: { episode_id: episodeId } } }))

export const getSymptomCatalog = () => unwrap(api.GET('/api/v1/episodes/symptom-catalog'))

export const listAdministrations = (personId: string) =>
  unwrap(api.GET('/api/v1/episodes/administrations', { params: { query: { person_id: personId, limit: 50 } } }))

export const createEpisode = (body: Schemas['EpisodeCreate']) => unwrap(api.POST('/api/v1/episodes', { body }))

export const updateEpisode = (episodeId: string, body: Schemas['EpisodeUpdate']) =>
  unwrap(api.PATCH('/api/v1/episodes/{episode_id}', { params: { path: { episode_id: episodeId } }, body }))

export const deleteEpisode = (episodeId: string) =>
  unwrap(api.DELETE('/api/v1/episodes/{episode_id}', { params: { path: { episode_id: episodeId } } }))

export const addTemperature = (episodeId: string, body: Schemas['TemperatureCreate']) =>
  unwrap(api.POST('/api/v1/episodes/{episode_id}/temperatures', { params: { path: { episode_id: episodeId } }, body }))

export const deleteTemperature = (episodeId: string, observationId: string) =>
  unwrap(
    api.DELETE('/api/v1/episodes/{episode_id}/temperatures/{observation_id}', {
      params: { path: { episode_id: episodeId, observation_id: observationId } },
    }),
  )

export const addSymptom = (body: Schemas['SymptomCreate']) => unwrap(api.POST('/api/v1/episodes/symptoms', { body }))

export const updateSymptom = (symptomId: string, body: Schemas['SymptomUpdate']) =>
  unwrap(api.PATCH('/api/v1/episodes/symptoms/{symptom_id}', { params: { path: { symptom_id: symptomId } }, body }))

export const deleteSymptom = (symptomId: string) =>
  unwrap(api.DELETE('/api/v1/episodes/symptoms/{symptom_id}', { params: { path: { symptom_id: symptomId } } }))

export const addAdministration = (body: Schemas['AdministrationCreate']) =>
  unwrap(api.POST('/api/v1/episodes/administrations', { body }))

export const updateAdministration = (administrationId: string, body: Schemas['AdministrationUpdate']) =>
  unwrap(
    api.PATCH('/api/v1/episodes/administrations/{administration_id}', {
      params: { path: { administration_id: administrationId } },
      body,
    }),
  )

export const deleteAdministration = (administrationId: string) =>
  unwrap(
    api.DELETE('/api/v1/episodes/administrations/{administration_id}', {
      params: { path: { administration_id: administrationId } },
    }),
  )

/** Error text: module key `episodes:errors.<code>` first, then the common error texts. */
export function episodeError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    return t(`episodes:errors.${error.code}`, { defaultValue: errorMessage(error, t) })
  }
  if (error instanceof Error && error.message === 'invalid_number') return t('episodes:errors.invalid_number')
  return errorMessage(error, t)
}

/** "38,5" / "38.5" -> 38.5; throws `invalid_number`. */
export function parseDecimal(raw: string): number {
  const value = Number(raw.trim().replace(/\s/g, '').replace(',', '.'))
  if (!raw.trim() || !Number.isFinite(value)) throw new Error('invalid_number')
  return value
}

/** "Fiebersaft 1 Messlöffel" – medication label plus the dose text exactly as recorded. */
export function administrationText(item: Pick<Administration, 'medicationLabel' | 'doseText'>): string {
  return item.doseText ? `${item.medicationLabel} ${item.doseText.trim()}` : item.medicationLabel
}
