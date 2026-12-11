/**
 * Cell model of the hearing editor: every input of the grid is one text cell with a stable key
 * (`audiogram-right-air-1000`, `teoae-left-snr`, `caloric-right-44-beats`, `caloric-spn-glp`, `caloric-sd-glp`,
 * `caloric-medium`). Stored measurements (camelCase) and capture payloads (snake_case) are converted to and from
 * these cells. Empty text means "not measured" (or "not printed").
 */
import { uiLocale } from '@/core/i18n'
import type {
  CaloricComparison,
  CaloricMedium,
  CaloricRun,
  CaloricSummary,
  Conduction,
  Ear,
  HearingComparisonPayload,
  HearingMeasurements,
  HearingPayload,
  SpontaneousNystagmus,
} from './types'

export const EARS: Ear[] = ['right', 'left']
export const CONDUCTIONS: Conduction[] = ['air', 'bone']
/** Audiogram columns in the order of the printed table. */
export const AUDIOGRAM_COLUMNS: Array<{ ear: Ear; conduction: Conduction }> = [
  { ear: 'right', conduction: 'air' },
  { ear: 'left', conduction: 'air' },
  { ear: 'right', conduction: 'bone' },
  { ear: 'left', conduction: 'bone' },
]
export const STANDARD_FREQUENCIES = [125, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000]
export const TEMPERATURES = [30, 44] as const
export const TEOAE_METRICS = ['reproducibility', 'snr', 'stability', 'peak'] as const
/** Irrigation runs in the order of the printed caloric table: "LU 44° R", "LU 44° L", "LU 30° L", "LU 30° R". */
export const CALORIC_RUNS: ReadonlyArray<{ ear: Ear; temperatureC: (typeof TEMPERATURES)[number] }> = [
  { ear: 'right', temperatureC: 44 },
  { ear: 'left', temperatureC: 44 },
  { ear: 'left', temperatureC: 30 },
  { ear: 'right', temperatureC: 30 },
]
/** Columns of the caloric table: "Richtung | Schlagzahl | GLP [°/s] | t [s]". */
export const CALORIC_COLUMNS = ['direction', 'beats', 'glp', 'time'] as const
/** Summary rows below the runs: "SD %" (side difference) and "RU" (directional preponderance). */
export const COMPARISON_ROWS = ['sd', 'ru'] as const
export const COMPARISON_COLUMNS = ['beats', 'glp', 'time'] as const
export const CALORIC_MEDIA: CaloricMedium[] = ['air', 'water']
export const CALORIC_MEDIUM_KEY = 'caloric-medium'
export const SPONTANEOUS_CONSIDERED_KEY = 'caloric-spn-considered'
export const MAX_AUDIOGRAM_POINTS = 512
const AUDIOGRAM_RANGE = [-30, 150] as const
const PERCENT_RANGE = [0, 100] as const
const TIME_RANGE = [0, Infinity] as const
const FREQUENCY_RANGE = [20, 20_000] as const

export type Section = 'audiogram' | 'teoae' | 'caloric'
export type TeoaeMetric = (typeof TEOAE_METRICS)[number]
export type CaloricColumn = (typeof CALORIC_COLUMNS)[number]
export type ComparisonRow = (typeof COMPARISON_ROWS)[number]
export type ComparisonColumn = (typeof COMPARISON_COLUMNS)[number]
export type CellValues = Record<string, string>
export type CellErrors = Partial<Record<string, Section>>

type TeoaeEntry = NonNullable<HearingPayload['teoae']>[number]
type CaloricEntry = NonNullable<HearingPayload['caloric']>[number]
type SummaryPayload = NonNullable<HearingPayload['caloric_summary']>
type SpontaneousPayload = NonNullable<SummaryPayload['spontaneous']>

const TEOAE_PAYLOAD = { reproducibility: 'reproducibility_pct', snr: 'snr_db', stability: 'stability_pct', peak: 'peak_db' } as const
const TEOAE_STORED = { reproducibility: 'reproducibilityPct', snr: 'snrDb', stability: 'stabilityPct', peak: 'peakDb' } as const
const TEOAE_RANGES: Partial<Record<TeoaeMetric, readonly [number, number]>> = { reproducibility: PERCENT_RANGE, stability: PERCENT_RANGE }
const RUN_PAYLOAD = { direction: 'direction', beats: 'beats', glp: 'glp_deg_per_second', time: 'time_s' } as const
const COMPARISON_PAYLOAD = { beats: 'beats', glp: 'glp', time: 'time_s' } as const
const SUMMARY_PAYLOAD = { sd: 'side_difference', ru: 'directional_preponderance' } as const
const SUMMARY_STORED = { sd: 'sideDifference', ru: 'directionalPreponderance' } as const
/** Payload field → column, for JSON pointers of checks (`/caloric/2/time_s`). */
const FIELD_COLUMN: Record<string, CaloricColumn> = { direction: 'direction', beats: 'beats', glp_deg_per_second: 'glp', glp: 'glp', time_s: 'time' }
const DIRECTIONS: Record<string, Ear> = { r: 'right', re: 'right', rechts: 'right', right: 'right', l: 'left', li: 'left', links: 'left', left: 'left' }

export const audiogramKey = (ear: Ear, conduction: Conduction, frequencyHz: number) => `audiogram-${ear}-${conduction}-${frequencyHz}`
export const teoaeKey = (ear: Ear, metric: TeoaeMetric) => `teoae-${ear}-${metric}`
export const caloricKey = (ear: Ear, temperatureC: number, column: CaloricColumn = 'glp') => `caloric-${ear}-${temperatureC}-${column}`
export const spontaneousKey = (column: CaloricColumn) => `caloric-spn-${column}`
export const comparisonKey = (row: ComparisonRow, column: ComparisonColumn) => `caloric-${row}-${column}`
export const sectionOf = (key: string) => key.split('-')[0] as Section

/** Empty input is a missing measurement (`null`); text that is not a number is `NaN`. Accepts `,` and `−`. */
export function parseNumber(raw: string): number | null {
  const text = raw.trim().replace(/^[−–]/, '-').replace(',', '.')
  if (!text) return null
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return NaN
  return Number(text)
}

/** Nystagmus direction as typed: `R`/`rechts`/`right` or `L`/`links`/`left`; empty is `null`. */
export function parseDirection(raw: string): Ear | null | 'invalid' {
  if (!raw.trim()) return null
  return DIRECTIONS[raw.toLowerCase().replace(/[^a-zäöü]/g, '')] ?? 'invalid'
}

/** Number as cell text in the UI language (decimal comma in German). Text (an unparsed cell) stays as it is. */
export function cellText(value: number | string | null | undefined): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  return value.toLocaleString(uiLocale(), { useGrouping: false, maximumFractionDigits: 20 })
}

/** Direction as printed on the table (`R`/`L`); text that is not a direction stays as it is. */
export function directionText(value: string | null | undefined): string {
  if (value === 'right') return 'R'
  if (value === 'left') return 'L'
  return value ?? ''
}

/** A new frequency for the grid, or `null` when the text is not a whole number in 20–20,000 Hz. */
export function parseFrequency(raw: string): number | null {
  const value = parseNumber(raw)
  if (value === null || !Number.isInteger(value) || value < FREQUENCY_RANGE[0] || value > FREQUENCY_RANGE[1]) return null
  return value
}

export function withFrequencies(frequencies: Iterable<number>): number[] {
  return [...new Set([...STANDARD_FREQUENCIES, ...frequencies])].sort((a, b) => a - b)
}

const summaryRows = (summary: CaloricSummary | null | undefined) =>
  summary ? [summary.spontaneous, summary.sideDifference, summary.directionalPreponderance].filter(Boolean).length : 0

export function measurementCount(measurements: HearingMeasurements | undefined): number {
  if (!measurements) return 0
  return measurements.audiogram.length + measurements.teoae.length + measurements.caloric.length + summaryRows(measurements.caloricSummary)
}

/** Drop the keys without a value (fields added later stay out of a payload unless they hold something). */
function filled<T extends object>(entries: T): Partial<T> {
  return Object.fromEntries(Object.entries(entries).filter(([, value]) => value !== null && value !== undefined && value !== '')) as Partial<T>
}

const hasValue = (entries: object) => Object.values(entries).some((value) => value !== null && value !== undefined && value !== '')

export interface CellModel {
  values: CellValues
  frequencies: number[]
  /** Keys for which the source held different values (the first one is shown). */
  conflicts: Record<string, string[]>
}

/** Audiogram cells whose value the reading took from the chart instead of a printed number (`from_chart`). */
export function chartKeysOf(payload: HearingPayload): Set<string> {
  return new Set((payload.audiogram ?? []).filter((v) => v.from_chart === true).map((v) => audiogramKey(v.ear, v.conduction, v.frequency_hz)))
}

/** `from_chart: true` for a cell that is still the value read from the chart; nothing otherwise. */
const chartMark = (chartKeys: ReadonlySet<string> | undefined, key: string) => (chartKeys?.has(key) ? { from_chart: true } : {})

export function cellsFromMeasurements(measurements: HearingMeasurements): CellModel {
  return cellsFromPayload(payloadFromMeasurements(measurements, {}))
}

/** Key of the payload entry a JSON pointer points into (`/audiogram/3/db_hl` → `audiogram-right-air-1000`). */
export function keyForPointer(payload: HearingPayload, pointer: string): string | null {
  const [, section, index, field] = pointer.split('/')
  if (section === 'caloric_summary') {
    if (index === 'spontaneous') return field === 'considered' ? SPONTANEOUS_CONSIDERED_KEY : spontaneousKey(FIELD_COLUMN[field] ?? 'glp')
    const row = COMPARISON_ROWS.find((name) => SUMMARY_PAYLOAD[name] === index)
    if (!row) return null
    const column = FIELD_COLUMN[field]
    return comparisonKey(row, column && column !== 'direction' ? column : 'glp')
  }
  const position = Number(index)
  if (!Number.isInteger(position)) return null
  if (section === 'audiogram') {
    const entry = payload.audiogram?.[position]
    return entry ? audiogramKey(entry.ear, entry.conduction, entry.frequency_hz) : null
  }
  if (section === 'teoae') {
    const entry = payload.teoae?.[position]
    if (!entry) return null
    const metric = TEOAE_METRICS.find((name) => TEOAE_PAYLOAD[name] === field) ?? 'reproducibility'
    return teoaeKey(entry.ear, metric)
  }
  if (section === 'caloric') {
    const entry = payload.caloric?.[position]
    if (!entry) return null
    return field === 'medium' ? CALORIC_MEDIUM_KEY : caloricKey(entry.ear, entry.temperature_c, FIELD_COLUMN[field] ?? 'glp')
  }
  return null
}

/** JSON pointer of the value behind a cell in a payload built by `payloadFromCells` (for the review bookkeeping). */
export function pointerForKey(payload: HearingPayload, key: string): string | null {
  const [section, a, b, c] = key.split('-')
  if (section === 'audiogram') {
    const index = (payload.audiogram ?? []).findIndex((v) => v.ear === a && v.conduction === b && v.frequency_hz === Number(c))
    return index < 0 ? null : `/audiogram/${index}/db_hl`
  }
  if (section === 'teoae') {
    const index = (payload.teoae ?? []).findIndex((v) => v.ear === a)
    return index < 0 ? null : `/teoae/${index}/${TEOAE_PAYLOAD[b as TeoaeMetric] ?? 'reproducibility_pct'}`
  }
  if (key === CALORIC_MEDIUM_KEY) {
    return (payload.caloric ?? []).length > 0 ? '/caloric/0/medium' : null
  }
  if (a === 'spn') {
    if (!payload.caloric_summary?.spontaneous) return null
    return `/caloric_summary/spontaneous/${b === 'considered' ? 'considered' : RUN_PAYLOAD[b as CaloricColumn]}`
  }
  if (a === 'sd' || a === 'ru') {
    const row = SUMMARY_PAYLOAD[a]
    return payload.caloric_summary?.[row] ? `/caloric_summary/${row}/${COMPARISON_PAYLOAD[b as ComparisonColumn]}` : null
  }
  const index = (payload.caloric ?? []).findIndex((v) => v.ear === a && v.temperature_c === Number(b))
  return index < 0 ? null : `/caloric/${index}/${RUN_PAYLOAD[(c ?? 'glp') as CaloricColumn]}`
}

export function cellsFromPayload(payload: HearingPayload): CellModel {
  const values: CellValues = {}
  const conflicts: Record<string, string[]> = {}
  const put = (key: string, text: string) => {
    if (!text) return
    if (key in values) {
      if (values[key] !== text) conflicts[key] = [...new Set([...(conflicts[key] ?? [values[key]]), text])]
      return
    }
    values[key] = text
  }
  for (const v of payload.audiogram ?? []) put(audiogramKey(v.ear, v.conduction, v.frequency_hz), cellText(v.db_hl))
  for (const v of payload.teoae ?? []) {
    for (const metric of TEOAE_METRICS) put(teoaeKey(v.ear, metric), cellText(v[TEOAE_PAYLOAD[metric]]))
  }
  for (const v of payload.caloric ?? []) {
    put(caloricKey(v.ear, v.temperature_c, 'direction'), directionText(v.direction))
    put(caloricKey(v.ear, v.temperature_c, 'beats'), cellText(v.beats))
    put(caloricKey(v.ear, v.temperature_c, 'glp'), cellText(v.glp_deg_per_second))
    put(caloricKey(v.ear, v.temperature_c, 'time'), cellText(v.time_s))
    put(CALORIC_MEDIUM_KEY, v.medium ?? '')
  }
  const spontaneous = payload.caloric_summary?.spontaneous
  if (spontaneous) {
    put(spontaneousKey('direction'), directionText(spontaneous.direction))
    put(spontaneousKey('beats'), cellText(spontaneous.beats))
    put(spontaneousKey('glp'), cellText(spontaneous.glp_deg_per_second))
    put(spontaneousKey('time'), cellText(spontaneous.time_s))
    put(SPONTANEOUS_CONSIDERED_KEY, spontaneous.considered === true ? 'yes' : spontaneous.considered === false ? 'no' : '')
  }
  for (const row of COMPARISON_ROWS) {
    const comparison = payload.caloric_summary?.[SUMMARY_PAYLOAD[row]]
    for (const column of COMPARISON_COLUMNS) put(comparisonKey(row, column), cellText(comparison?.[COMPARISON_PAYLOAD[column]]))
  }
  const frequencies = (payload.audiogram ?? []).map((v) => v.frequency_hz).filter((hz) => Number.isFinite(hz))
  return { values, frequencies: withFrequencies(frequencies), conflicts }
}

const mediumOf = (values: CellValues): CaloricMedium | null => CALORIC_MEDIA.find((medium) => medium === values[CALORIC_MEDIUM_KEY]) ?? null
const consideredOf = (values: CellValues): boolean | null =>
  values[SPONTANEOUS_CONSIDERED_KEY] === 'yes' ? true : values[SPONTANEOUS_CONSIDERED_KEY] === 'no' ? false : null

/** Validate all cells (ranges as in the backend) and build the measurements. */
export function collect(values: CellValues, frequencies: number[]) {
  const errors: CellErrors = {}
  const read = (key: string, [min, max]: readonly [number, number] = [-Infinity, Infinity], integer = false) => {
    const value = parseNumber(values[key] ?? '')
    if (value === null) return null
    if (!Number.isFinite(value) || value < min || value > max || (integer && !Number.isInteger(value))) {
      errors[key] = sectionOf(key)
      return null
    }
    return value
  }
  const readDirection = (key: string) => {
    const value = parseDirection(values[key] ?? '')
    if (value !== 'invalid') return value
    errors[key] = sectionOf(key)
    return null
  }

  const measurements: HearingMeasurements = { audiogram: [], teoae: [], caloric: [], caloricSummary: null }
  for (const ear of EARS) {
    for (const conduction of CONDUCTIONS) {
      for (const frequencyHz of frequencies) {
        const dbHl = read(audiogramKey(ear, conduction, frequencyHz), AUDIOGRAM_RANGE)
        if (dbHl !== null) measurements.audiogram.push({ ear, conduction, frequencyHz, dbHl })
      }
    }
  }
  for (const ear of EARS) {
    const [reproducibilityPct, snrDb, stabilityPct, peakDb] = TEOAE_METRICS.map((metric) => read(teoaeKey(ear, metric), TEOAE_RANGES[metric]))
    const entry = { ear, reproducibilityPct, snrDb, stabilityPct, peakDb }
    if (hasValue({ reproducibilityPct, snrDb, stabilityPct, peakDb })) measurements.teoae.push(entry)
  }
  const medium = mediumOf(values)
  for (const ear of EARS) {
    for (const temperatureC of TEMPERATURES) {
      const cells = {
        direction: readDirection(caloricKey(ear, temperatureC, 'direction')),
        beats: read(caloricKey(ear, temperatureC, 'beats'), undefined, true),
        glpDegPerSecond: read(caloricKey(ear, temperatureC, 'glp')),
        timeS: read(caloricKey(ear, temperatureC, 'time'), TIME_RANGE),
      }
      if (hasValue(cells)) measurements.caloric.push({ ear, temperatureC, medium, ...cells } satisfies CaloricRun)
    }
  }
  const spontaneous: SpontaneousNystagmus = {
    direction: readDirection(spontaneousKey('direction')),
    beats: read(spontaneousKey('beats'), undefined, true),
    glpDegPerSecond: read(spontaneousKey('glp')),
    timeS: read(spontaneousKey('time'), TIME_RANGE),
    considered: consideredOf(values),
  }
  const comparison = (row: ComparisonRow): CaloricComparison | null => {
    const cells = { beats: read(comparisonKey(row, 'beats')), glp: read(comparisonKey(row, 'glp')), timeS: read(comparisonKey(row, 'time')) }
    return hasValue(cells) ? cells : null
  }
  const summary: CaloricSummary = {
    spontaneous: hasValue(spontaneous) ? spontaneous : null,
    sideDifference: comparison('sd'),
    directionalPreponderance: comparison('ru'),
  }
  if (hasValue(summary)) measurements.caloricSummary = summary
  return { measurements, errors, tooMany: measurements.audiogram.length > MAX_AUDIOGRAM_POINTS }
}

function comparisonPayload(comparison: CaloricComparison | null | undefined): HearingComparisonPayload | null {
  if (!comparison) return null
  const entry = filled({ beats: comparison.beats, glp: comparison.glp, time_s: comparison.timeS })
  return hasValue(entry) ? entry : null
}

/**
 * Stored measurements → capture payload; date and practice are kept from `base`. `chartKeys`: audiogram cells that
 * still hold the value read from the chart (they keep `from_chart`).
 */
export function payloadFromMeasurements(measurements: HearingMeasurements, base: HearingPayload, chartKeys?: ReadonlySet<string>): HearingPayload {
  const payload: HearingPayload = {
    ...base,
    audiogram: measurements.audiogram.map((v) => ({
      ear: v.ear,
      conduction: v.conduction,
      frequency_hz: v.frequencyHz,
      db_hl: v.dbHl,
      ...chartMark(chartKeys, audiogramKey(v.ear, v.conduction, v.frequencyHz)),
    })),
    teoae: measurements.teoae.map((v) => ({
      ear: v.ear,
      reproducibility_pct: v.reproducibilityPct ?? null,
      snr_db: v.snrDb ?? null,
      ...filled({ stability_pct: v.stabilityPct, peak_db: v.peakDb }),
    })),
    caloric: measurements.caloric.map((v) => ({
      ear: v.ear,
      temperature_c: v.temperatureC,
      glp_deg_per_second: v.glpDegPerSecond ?? null,
      ...filled({ medium: v.medium, direction: v.direction, beats: v.beats, time_s: v.timeS }),
    })),
  }
  const summary = measurements.caloricSummary
  const spontaneous = summary?.spontaneous
    ? filled({
        direction: summary.spontaneous.direction,
        beats: summary.spontaneous.beats,
        glp_deg_per_second: summary.spontaneous.glpDegPerSecond,
        time_s: summary.spontaneous.timeS,
        considered: summary.spontaneous.considered,
      })
    : {}
  const rows = filled({
    spontaneous: hasValue(spontaneous) ? spontaneous : null,
    side_difference: comparisonPayload(summary?.sideDifference),
    directional_preponderance: comparisonPayload(summary?.directionalPreponderance),
  })
  if (hasValue(rows)) payload.caloric_summary = rows
  return payload
}

/**
 * Cells → payload for the review queue. A cell that is not a number keeps its text, so saving fails loudly on the
 * server instead of dropping the value; numbers outside the range are kept for the server checks as well.
 * `chartKeys`: audiogram cells that still hold the value read from the chart (they keep `from_chart`).
 */
export function payloadFromCells(values: CellValues, frequencies: number[], base: HearingPayload, chartKeys?: ReadonlySet<string>): HearingPayload {
  const read = (key: string): number | string | null => {
    const raw = values[key] ?? ''
    const value = parseNumber(raw)
    if (value === null) return null
    return Number.isFinite(value) ? value : raw.trim()
  }
  const readDirection = (key: string): Ear | string | null => {
    const value = parseDirection(values[key] ?? '')
    return value === 'invalid' ? (values[key] ?? '').trim() : value
  }
  const audiogram: NonNullable<HearingPayload['audiogram']> = []
  for (const ear of EARS) {
    for (const conduction of CONDUCTIONS) {
      for (const frequencyHz of frequencies) {
        const key = audiogramKey(ear, conduction, frequencyHz)
        const dbHl = read(key)
        if (dbHl !== null) audiogram.push({ ear, conduction, frequency_hz: frequencyHz, db_hl: dbHl, ...chartMark(chartKeys, key) })
      }
    }
  }
  const teoae: TeoaeEntry[] = []
  for (const ear of EARS) {
    const [reproducibility, snr, stability, peak] = TEOAE_METRICS.map((metric) => read(teoaeKey(ear, metric)))
    if (hasValue({ reproducibility, snr, stability, peak })) {
      teoae.push({ ear, reproducibility_pct: reproducibility, snr_db: snr, ...filled({ stability_pct: stability, peak_db: peak }) })
    }
  }
  const medium = mediumOf(values)
  const caloric: CaloricEntry[] = []
  for (const ear of EARS) {
    for (const temperatureC of TEMPERATURES) {
      const glp = read(caloricKey(ear, temperatureC, 'glp'))
      const more = filled({
        direction: readDirection(caloricKey(ear, temperatureC, 'direction')),
        beats: read(caloricKey(ear, temperatureC, 'beats')),
        time_s: read(caloricKey(ear, temperatureC, 'time')),
      })
      if (glp !== null || hasValue(more)) caloric.push({ ear, temperature_c: temperatureC, glp_deg_per_second: glp, ...filled({ medium }), ...more })
    }
  }
  const spontaneous: SpontaneousPayload = filled({
    direction: readDirection(spontaneousKey('direction')),
    beats: read(spontaneousKey('beats')),
    glp_deg_per_second: read(spontaneousKey('glp')),
    time_s: read(spontaneousKey('time')),
    considered: consideredOf(values),
  })
  const comparison = (row: ComparisonRow) => {
    const entry = filled({ beats: read(comparisonKey(row, 'beats')), glp: read(comparisonKey(row, 'glp')), time_s: read(comparisonKey(row, 'time')) })
    return hasValue(entry) ? entry : null
  }
  const summary: SummaryPayload = filled({
    spontaneous: hasValue(spontaneous) ? spontaneous : null,
    side_difference: comparison('sd'),
    directional_preponderance: comparison('ru'),
  })
  return { ...base, audiogram, teoae, caloric, ...(hasValue(summary) ? { caloric_summary: summary } : {}) }
}

/** The stored summary row behind `sd`/`ru`. */
export const comparisonOf = (summary: CaloricSummary | null | undefined, row: ComparisonRow) => summary?.[SUMMARY_STORED[row]] ?? null
/** Stored TEOAE value of a metric. */
export const teoaeValue = (entry: HearingMeasurements['teoae'][number] | undefined, metric: TeoaeMetric) => entry?.[TEOAE_STORED[metric]] ?? null
