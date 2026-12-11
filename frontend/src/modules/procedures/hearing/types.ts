import type { Schemas } from '@/core/api'

export type HearingMeasurements = Schemas['HearingMeasurements-Output']
export type Ear = HearingMeasurements['audiogram'][number]['ear']
export type Conduction = HearingMeasurements['audiogram'][number]['conduction']
export type CaloricRun = HearingMeasurements['caloric'][number]
export type CaloricMedium = NonNullable<CaloricRun['medium']>
export type CaloricSummary = NonNullable<HearingMeasurements['caloricSummary']>
export type SpontaneousNystagmus = NonNullable<CaloricSummary['spontaneous']>
export type CaloricComparison = NonNullable<CaloricSummary['sideDifference']>

/** A number, or the raw text of a cell that is not a number yet (the server refuses it). */
type Typed = number | string | null

/**
 * Payload of the capture kind `procedures.hearing` (snake_case like every capture payload). While a person is still
 * typing, a value may hold the raw text of a cell that is not a number yet; the server then refuses it. Fields added
 * later (stability, peak, the caloric columns and summary) are optional: older suggestions do not have them.
 */
export interface HearingPayload {
  performed_on?: string | null
  provider_name?: string | null
  /** `from_chart`: read off a symbol of the printed chart, not printed as a number (left out while false). */
  audiogram?: Array<{ ear: Ear; conduction: Conduction; frequency_hz: number; db_hl: number | string; from_chart?: boolean }>
  teoae?: Array<{ ear: Ear; reproducibility_pct: Typed; snr_db: Typed; stability_pct?: Typed; peak_db?: Typed }>
  caloric?: Array<{
    ear: Ear
    temperature_c: number
    glp_deg_per_second?: Typed
    medium?: CaloricMedium | null
    /** Nystagmus direction; raw text (`'R'`) while it is not read yet. */
    direction?: Ear | string | null
    beats?: Typed
    time_s?: Typed
  }>
  caloric_summary?: {
    spontaneous?: {
      direction?: Ear | string | null
      beats?: Typed
      glp_deg_per_second?: Typed
      time_s?: Typed
      considered?: boolean | null
    } | null
    side_difference?: HearingComparisonPayload | null
    directional_preponderance?: HearingComparisonPayload | null
  } | null
}

export interface HearingComparisonPayload {
  beats?: Typed
  glp?: Typed
  time_s?: Typed
}

export const HEARING_KIND = 'procedures.hearing'
