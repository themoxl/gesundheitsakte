/** Synthetic fixtures for the vitals tests (never real data). */
import type { ImportPreview, ImportRecord, Measurement, Series, TypeOverview } from './api'

export function fakeMeasurement(overrides: Partial<Measurement> = {}): Measurement {
  return {
    id: 'g1',
    personId: 'p1',
    type: 'bp',
    at: '2026-11-30T06:30:00Z',
    values: { systolic: 128, diastolic: 82, pulse: 64 },
    unit: 'mm[Hg]',
    units: { systolic: 'mm[Hg]', diastolic: 'mm[Hg]', pulse: '/min' },
    rawValues: { systolic: 128, diastolic: 82, pulse: 64 },
    rawUnits: { systolic: 'mm[Hg]', diastolic: 'mm[Hg]', pulse: '/min' },
    observationIds: { systolic: 'o1', diastolic: 'o2', pulse: 'o3' },
    source: 'manual',
    sourceRef: null,
    device: 'Oberarm-Messgerät (synthetisch)',
    note: 'nach dem Aufstehen',
    context: null,
    verified: true,
    importId: null,
    createdAt: '2026-11-30T06:31:00Z',
    ...overrides,
  }
}

export function fakeSeries(type = 'bp'): Series {
  if (type === 'bp') {
    return {
      type: 'bp',
      personId: 'p1',
      unit: 'mm[Hg]',
      bucket: 'raw',
      truncated: false,
      components: [
        { key: 'systolic', code: 'bp_systolic', points: [{ t: '2026-11-30T06:30:00Z', v: 128, min: null, max: null, n: 1, id: 'g1' }] },
        { key: 'diastolic', code: 'bp_diastolic', points: [{ t: '2026-11-30T06:30:00Z', v: 82, min: null, max: null, n: 1, id: 'g1' }] },
        { key: 'pulse', code: 'heart_rate', points: [{ t: '2026-11-30T06:30:00Z', v: 64, min: null, max: null, n: 1, id: 'g1' }] },
      ],
    }
  }
  return {
    type,
    personId: 'p1',
    unit: 'kg',
    bucket: 'raw',
    truncated: false,
    components: [{ key: 'value', code: 'body_weight', points: [{ t: '2026-11-30T06:30:00Z', v: 72.4, min: null, max: null, n: 1, id: 'w1' }] }],
  }
}

export function fakeOverview(): TypeOverview[] {
  return [
    { type: 'bp', code: 'blood_pressure', unit: 'mm[Hg]', count: 12, latest: fakeMeasurement() },
    { type: 'pulse', code: 'heart_rate', unit: '/min', count: 12, latest: fakeMeasurement({ id: 'o3', type: 'pulse', values: { value: 64 }, unit: '/min' }) },
    { type: 'weight', code: 'body_weight', unit: 'kg', count: 0, latest: null },
  ]
}

export function fakePreview(overrides: Partial<ImportPreview> = {}): ImportPreview {
  const headers = ['Datum', 'Morgens Sys', 'Morgens Dia', 'Morgens Puls', 'Abends Sys', 'Abends Dia', 'Abends Puls']
  return {
    filename: 'tagebuch.xlsx',
    fileFormat: 'xlsx',
    sheets: ['Tagebuch'],
    sheet: 'Tagebuch',
    headerRow: 0,
    headers,
    sample: [['2026-11-02', '130', '85', '68', '124', '80', '72']],
    layout: 'diary',
    options: {
      sheet: 'Tagebuch',
      headerRow: 0,
      columns: [
        { index: 0, field: 'date', slot: null, unit: null },
        { index: 1, field: 'systolic', slot: 'morning', unit: null },
        { index: 2, field: 'diastolic', slot: 'morning', unit: null },
        { index: 3, field: 'pulse', slot: 'morning', unit: null },
        { index: 4, field: 'systolic', slot: 'evening', unit: null },
        { index: 5, field: 'diastolic', slot: 'evening', unit: null },
        { index: 6, field: 'pulse', slot: 'evening', unit: null },
      ],
      slotTimes: { morning: '08:00', noon: '12:00', evening: '20:00', night: '22:00' },
      dateOrder: 'dmy',
      timezone: 'Europe/Berlin',
      defaultTime: '12:00',
    },
    rows: [
      { row: 2, slot: 'morning', type: 'bp', at: '2026-11-02T07:00:00Z', values: { systolic: 130, diastolic: 85, pulse: 68 }, units: {}, note: null, device: null, errors: [], status: 'new', duplicateOf: null },
      { row: 2, slot: 'evening', type: 'bp', at: '2026-11-02T19:00:00Z', values: { systolic: 124, diastolic: 80, pulse: 72 }, units: {}, note: null, device: null, errors: [], status: 'duplicate', duplicateOf: 'g9' },
      { row: 3, slot: 'morning', type: 'bp', at: '2026-11-03T07:00:00Z', values: { systolic: 1270, diastolic: 83, pulse: 65 }, units: {}, note: null, device: null, errors: ['implausible_value:systolic'], status: 'error', duplicateOf: null },
    ],
    counts: { new: 1, duplicate: 1, error: 1, total: 3 },
    ...overrides,
  }
}

export function fakeImportRecord(overrides: Partial<ImportRecord> = {}): ImportRecord {
  return {
    id: 'i1',
    personId: 'p1',
    kind: 'table',
    filename: 'tagebuch.xlsx',
    fileFormat: 'xlsx',
    layout: 'diary',
    status: 'done',
    createdCount: 1,
    duplicateCount: 1,
    rejectedCount: 1,
    progress: null,
    jobId: null,
    error: null,
    createdAt: '2026-12-01T10:00:00Z',
    finishedAt: '2026-12-01T10:00:01Z',
    ...overrides,
  }
}
