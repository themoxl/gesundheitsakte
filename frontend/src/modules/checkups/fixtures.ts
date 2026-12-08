/** Synthetic API responses for the checkups tests (never real data). */
import type { Bonus, CheckupEntry, CheckupRule, CheckupStatus, RuleStatus } from './api'

const URL_GBA = 'https://www.g-ba.de/example-synthetic'

export function makeRule(id: string, de: string, extra: Partial<CheckupRule> = {}): CheckupRule {
  return {
    id,
    names: { de, en: `${de} (en)` },
    group: 'cancer',
    sex: 'any',
    age: { min: 35, max: null },
    window: null,
    tolerance: null,
    interval: { type: 'calendar_year_gap', years: null, maxCount: null, calendarYears: 2 },
    sourceUrl: URL_GBA,
    source: 'Synthetische Richtlinie',
    authority: 'G-BA',
    notes: { de: 'Synthetische Notiz zur Regel.', en: 'Synthetic note.' },
    needsReview: false,
    validFrom: '2026-01-01',
    validUntil: null,
    reviewBy: '2027-12-31',
    startUnknown: false,
    file: 'test.yaml',
    ...extra,
  }
}

export function makeStatus(ruleId: string, de: string, extra: Partial<RuleStatus> = {}): RuleStatus {
  return {
    ruleId,
    names: { de, en: `${de} (en)` },
    group: 'cancer',
    intervalType: 'calendar_year_gap',
    state: 'due',
    applicable: true,
    reasonCode: 'interval_elapsed',
    reasonParams: {},
    nextDue: '2025-01-01',
    nextDuePrecision: 'month',
    dueUntil: null,
    windowStart: '2019-02-10',
    windowEnd: null,
    lastEntry: { id: 'e1', doneOn: '2023-05-01', precision: 'month' },
    entryCount: 1,
    sourceUrl: URL_GBA,
    authority: 'G-BA',
    needsReview: false,
    notes: null,
    reviewBy: null,
    ...extra,
  }
}

export function makeEntry(id: string, extra: Partial<CheckupEntry> = {}): CheckupEntry {
  return {
    id,
    personId: 'p1',
    ruleId: 'skin_cancer_35',
    title: null,
    doneOn: '2023-05-01',
    precision: 'month',
    providerId: null,
    providerName: 'Hautarztpraxis Synthetisch',
    documentId: null,
    notes: null,
    createdAt: '2026-01-01T10:00:00Z',
    updatedAt: '2026-01-01T10:00:00Z',
    ...extra,
  }
}

export const rules = {
  items: [
    makeRule('skin_cancer_35', 'Hautkrebs-Screening'),
    makeRule('colonoscopy', 'Darmkrebs-Früherkennung: Koloskopie', {
      needsReview: true,
      interval: { type: 'every_n_years', years: 10, maxCount: 2, calendarYears: null },
    }),
    makeRule('u9', 'U9', { group: 'child', age: null, interval: { type: 'child_window', years: null, maxCount: null, calendarYears: null } }),
  ],
  total: 3,
}

export function makeStatusResponse(extra: Partial<CheckupStatus> = {}): CheckupStatus {
  return {
    personId: 'p1',
    today: '2026-12-03',
    birthDateMissing: false,
    sexMissing: false,
    items: [
      makeStatus('skin_cancer_35', 'Hautkrebs-Screening'),
      makeStatus('colonoscopy', 'Darmkrebs-Früherkennung: Koloskopie', {
        state: 'not_yet',
        reasonCode: 'age_not_reached',
        nextDue: '2027-02-10',
        nextDuePrecision: 'day',
        lastEntry: null,
        entryCount: 0,
        needsReview: true,
      }),
      makeStatus('u9', 'U9', { state: 'not_applicable', applicable: false, reasonCode: 'window_passed', lastEntry: null }),
      makeStatus('mammography', 'Mammographie-Screening', {
        state: 'not_yet',
        reasonCode: 'age_not_reached',
        nextDue: '2034-05-14',
        nextDuePrecision: 'day',
        lastEntry: null,
        entryCount: 0,
      }),
    ],
    ...extra,
  }
}

export const entries = {
  items: [makeEntry('e1'), makeEntry('e2', { ruleId: null, title: 'Augenärztliche Kontrolle', doneOn: '2026-04-02', precision: 'day' })],
  total: 2,
}

export function makeBonus(extra: Partial<Bonus> = {}): Bonus {
  const year = (y: number, status: Bonus['years'][number]['status'], inStreak = true) => ({
    year: y,
    mode: 'year' as const,
    entryCount: status === 'done' ? 1 : 0,
    firstHalf: null,
    secondHalf: null,
    status,
    inStreak,
  })
  return {
    personId: 'p1',
    today: '2026-12-03',
    available: true,
    ruleIds: ['dental_adult', 'dental_child'],
    years: [
      year(2018, 'gap', false),
      year(2019, 'done'),
      year(2020, 'exempt'),
      year(2021, 'done'),
      year(2022, 'tolerated_gap'),
      year(2023, 'done'),
      year(2024, 'done'),
      year(2025, 'done'),
      year(2026, 'open', false),
    ],
    streakYears: 7,
    streakStart: 2019,
    streakEnd: 2025,
    toleratedGapYear: 2022,
    exemptYears: [2020],
    toleratedGaps: 1,
    percent: 70,
    levels: [
      { years: 0, percent: 60 },
      { years: 5, percent: 70 },
      { years: 10, percent: 75 },
    ],
    nextLevel: { years: 10, percent: 75 },
    yearsToNextLevel: 3,
    birthDateMissing: false,
    needsReview: false,
    sources: [{ label: '§55 SGB V', url: 'https://www.gesetze-im-internet.de/example-synthetic' }],
    notes: { de: 'Synthetische Bonusheft-Notiz.', en: 'Synthetic bonus note.' },
    unverifiedNotes: [{ de: 'Ab 01.01.2027 soll der Zuschuss um 10 Prozentpunkte niedriger sein [ungeprüft].', en: 'Synthetic.' }],
    ...extra,
  }
}
