/** Synthetic fixtures for the labs tests (fictional values, no real data). */
import type { CsvPreview, LabCatalog, LabMatrix, LabSeries, LabValue, MatrixCell } from './api'

export const catalog: LabCatalog = {
  panels: [
    { id: 'blutbild', order: 0, count: 2 },
    { id: 'glukose', order: 7, count: 1 },
  ],
  codes: [
    {
      id: 'hb', names: { de: 'Hämoglobin', en: 'Hemoglobin' }, panel: 'blutbild', loinc: '718-7', canonicalUnit: 'g/dL',
      conventionalUnit: 'g/dL', siUnit: 'mmol/L', plausibleMin: 2, plausibleMax: 25, decimals: 1, valueType: 'quantity', sortOrder: 101,
    },
    {
      id: 'wbc', names: { de: 'Leukozyten', en: 'White blood cells' }, panel: 'blutbild', loinc: '6690-2', canonicalUnit: '10*3/uL',
      conventionalUnit: null, siUnit: null, plausibleMin: 0, plausibleMax: 500, decimals: 1, valueType: 'quantity', sortOrder: 108,
    },
    {
      id: 'glucose', names: { de: 'Glukose', en: 'Glucose' }, panel: 'glukose', loinc: '2345-7', canonicalUnit: 'mg/dL',
      conventionalUnit: 'mg/dL', siUnit: 'mmol/L', plausibleMin: 10, plausibleMax: 2000, decimals: 0, valueType: 'quantity', sortOrder: 801,
    },
  ],
  markers: [
    {
      id: 'tg_hdl_ratio', names: { de: 'TG/HDL-Quotient', en: 'TG/HDL ratio' }, inputs: ['triglycerides', 'hdl'], fallbackInputs: {},
      inputUnits: { triglycerides: 'mg/dL', hdl: 'mg/dL' }, formula: 'triglycerides / hdl', unit: '1', decimals: 2,
      description: null, reference: 'Testquelle 2003', sourceUrl: null,
    },
  ],
}

export function cell(date: string, valueNum: number | null, extra: Partial<MatrixCell> = {}): MatrixCell {
  return {
    date, observationId: `o-${date}`, valueNum, comparator: null, valueText: null, unit: 'g/dL', refLow: 12, refHigh: 16, refText: '12,0 - 16,0',
    refComparator: null, referenceStatus: 'within', labFlag: null, out: null, converted: false, count: 1, reportId: 'r1', documentId: null, pageNo: null, labName: 'Synthetisches Labor',
    inputIds: [], ...extra,
  }
}

export const matrix: LabMatrix = {
  personId: 'p1',
  unitSystem: 'conventional',
  dates: [
    { date: '2025-09-01', reportIds: ['r0'], labNames: ['Synthetisches Labor'] },
    { date: '2026-03-12', reportIds: ['r1'], labNames: ['Synthetisches Labor'] },
  ],
  rows: [
    {
      key: 'hb', kind: 'code', code: 'hb', name: 'Hämoglobin', names: { de: 'Hämoglobin', en: 'Hemoglobin' }, panel: 'blutbild', unit: 'g/dL',
      decimals: 1, sortOrder: 101,
      cells: [cell('2025-09-01', 13.4, { observationId: 'v0' }), cell('2026-03-12', 16.8, { observationId: 'v1', out: 'H', referenceStatus: 'above', labFlag: 'H' })],
    },
    {
      key: 'glucose', kind: 'code', code: 'glucose', name: 'Glukose', names: { de: 'Glukose', en: 'Glucose' }, panel: 'glukose', unit: 'mg/dL',
      decimals: 0, sortOrder: 801,
      cells: [cell('2026-03-12', 70, { observationId: 'v2', comparator: '<', unit: 'mg/dL', refLow: 70, refHigh: 99, refText: '70-99', out: 'L', referenceStatus: 'below' })],
    },
    {
      key: 'derived:tg_hdl_ratio', kind: 'derived', code: null, name: 'TG/HDL-Quotient', names: { de: 'TG/HDL-Quotient', en: 'TG/HDL ratio' },
      panel: 'derived', unit: '1', decimals: 2, sortOrder: 90000,
      cells: [cell('2026-03-12', 2.5, { observationId: null, unit: '1', refLow: null, refHigh: null, refText: null, referenceStatus: 'no_reference', inputIds: ['a', 'b'] })],
    },
  ],
  panels: [
    { id: 'blutbild', order: 0, count: 1 },
    { id: 'glukose', order: 7, count: 1 },
    { id: 'derived', order: 18, count: 1 },
  ],
  unverifiedCount: 1,
  totalValues: 3,
}

export function labValue(id: string, extra: Partial<LabValue> = {}): LabValue {
  return {
    id, personId: 'p1', code: 'hb', name: 'Hämoglobin', panel: 'blutbild', valueNum: 12.9, comparator: null, valueText: null, unit: 'g/dL',
    valueCanonical: 12.9, unitCanonical: 'g/dL', decimals: 1, effectiveAt: '2026-04-01T10:00:00Z', collectedOn: '2026-04-01', refLow: 12, refHigh: 16,
    refText: '12 - 16', refComparator: null, referenceStatus: 'within', labFlag: null, out: null, labName: 'Synthetisches Labor', source: 'document', reportId: 'r2', documentId: null,
    pageNo: null, captureId: null, verifiedAt: null, rawName: 'Hämoglobin (Hb)', rawValue: '12,9', rawUnit: 'g/dl', rawReference: '12 - 16',
    note: null, checks: null, createdAt: '2026-04-02T10:00:00Z', updatedAt: '2026-04-02T10:00:00Z', ...extra,
  }
}

export const series: LabSeries = {
  code: catalog.codes[2],
  unit: 'mg/dL',
  decimals: 0,
  unitSystem: 'conventional',
  availableSystems: ['conventional', 'si'],
  unverifiedCount: 0,
  points: [
    {
      observationId: 's1', date: '2024-02-01', valueNum: 90, comparator: null, valueText: null, unit: 'mg/dL', refLow: 70, refHigh: 99,
      refText: '70 - 99', refComparator: null, referenceStatus: 'within', labFlag: null, out: null, converted: false, labName: 'Synthetisches Labor', reportId: 'r1', documentId: 'd1',
      pageNo: 2, rawValue: '90', rawUnit: 'mg/dl', rawReference: '70 - 99',
    },
    {
      observationId: 's2', date: '2025-02-01', valueNum: 110, comparator: null, valueText: null, unit: 'mg/dL', refLow: 70, refHigh: 99,
      refText: '3,9 - 5,5', refComparator: null, referenceStatus: 'above', labFlag: null, out: 'H', converted: true, labName: 'Labor Nord', reportId: 'r2', documentId: null,
      pageNo: null, rawValue: '6,1', rawUnit: 'mmol/l', rawReference: '3,9 - 5,5',
    },
  ],
}

export const csvPreview: CsvPreview = {
  format: 'bloodwork',
  delimiter: ';',
  encoding: 'utf-8-sig',
  headers: ['Parameter', 'Einheit', 'Normbereich', 'Wert_12.03.2026', 'Status', 'Empfehlung'],
  mapping: {
    name: 'Parameter', unit: 'Einheit', reference: 'Normbereich', flag: null, value: null, date: null,
    valueColumns: { 'Wert_12.03.2026': '2026-03-12' }, defaultDate: null,
  },
  ignoredColumns: ['Status', 'Empfehlung'],
  rowCount: 1,
  dates: ['2026-03-12'],
  payload: {
    source: 'csv',
    items: [
      {
        raw_name: 'Hämoglobin', raw_value: '13,1', raw_unit: 'g/dl', raw_reference: '12,0 - 16,0', raw_date: 'Wert_12.03.2026',
        code: 'hb', code_source: 'catalog', collected_on: '2026-03-12', include: true, confirmed: false, value_num: 13.1, unit: 'g/dL',
        value_ok: true, no_result: false,
      },
    ],
  },
  checks: [{ item: '/items/0/code', rule: 'mapped', status: 'ok', message: 'Code zugeordnet', pageNo: null, bbox: null }],
  warnings: [],
}
