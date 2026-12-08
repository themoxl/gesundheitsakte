/** Synthetic fixtures for the episodes tests (fictional values only). */
import type { Administration, Episode, EpisodeDetail, Reading, Symptom } from './api'

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

export function fakeEpisode(overrides: Partial<Episode> = {}): Episode {
  return {
    id: 'e1',
    personId: 'p1',
    title: 'Fieber',
    startedAt: minutesAgo(2 * 1440 + 6 * 60),
    endedAt: null,
    notes: null,
    status: 'open',
    stats: {
      readingCount: 2,
      maxTemperature: 39.4,
      maxTemperatureAt: minutesAgo(1500),
      symptomCount: 1,
      administrationCount: 1,
      lastAdministrationAt: minutesAgo(250),
    },
    createdAt: minutesAgo(3000),
    updatedAt: minutesAgo(3000),
    ...overrides,
  }
}

export function fakeDetail(): EpisodeDetail {
  const episode = fakeEpisode()
  const readings: Reading[] = [
    { id: 'o1', value: 38.4, unit: 'Cel', at: minutesAgo(2000), site: 'ear', note: null, source: 'manual', linked: true },
    { id: 'o2', value: 39.4, unit: 'Cel', at: minutesAgo(1500), site: null, note: null, source: 'manual', linked: false },
  ]
  const symptoms: Symptom[] = [
    {
      id: 's1',
      personId: 'p1',
      episodeId: 'e1',
      at: minutesAgo(1900),
      symptom: 'cough',
      label: null,
      display: 'Husten',
      intensity: 2,
      note: null,
      createdAt: minutesAgo(1900),
    },
  ]
  const administration: Administration = {
    id: 'a1',
    personId: 'p1',
    episodeId: 'e1',
    at: minutesAgo(250.2),
    medicationLabel: 'Fiebersaft',
    doseText: '1 Messlöffel',
    refType: null,
    refId: null,
    refLabel: null,
    refUrl: null,
    note: null,
    createdAt: minutesAgo(250),
  }
  return {
    episode,
    readings,
    symptoms,
    administrations: [administration],
    lastAdministration: administration,
    maxReading: readings[1],
    temperaturePlausibleMin: 30,
    temperaturePlausibleMax: 45,
  }
}

export const fakeCatalog = [
  { id: 'fever', names: { de: 'Fieber', en: 'Fever' } },
  { id: 'cough', names: { de: 'Husten', en: 'Cough' } },
  { id: 'other', names: { de: 'Sonstiges', en: 'Other' } },
]
