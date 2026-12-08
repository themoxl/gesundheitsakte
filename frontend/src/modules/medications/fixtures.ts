/** Synthetic fixtures for the medications frontend tests (fictional names, synthetic PZNs). */
import type { Capture, Medication, MedicationDetail, Plan } from './api'

const stamp = '2026-11-20T09:00:00Z'

export const schedule = {
  id: 's2',
  medicationId: 'm1',
  kind: 'structured' as const,
  morning: '1',
  midday: '0',
  evening: '1',
  night: '0',
  text: null,
  unit: 'Stück',
  unitCode: null,
  weekday: null,
  validFrom: '2026-06-01',
  validTo: null,
  label: '1-0-1-0',
  dailyAmount: 2,
}

export const medication: Medication = {
  id: 'm1',
  personId: 'p1',
  name: 'Testpril Beispiel',
  ingredients: [{ name: 'Testpril', strength: '5 mg' }],
  strength: '5 mg',
  form: 'Tabletten',
  formCode: null,
  pzn: '09900015',
  atc: null,
  atcName: null,
  reason: 'Blutdruck',
  prescriberId: null,
  prescriberName: 'Hausarztpraxis am Musterplatz',
  prescriberLabel: 'Hausarztpraxis am Musterplatz',
  startDate: '2026-01-12',
  endDate: null,
  status: 'active',
  asNeeded: false,
  instructions: 'zum Frühstück',
  notes: null,
  source: 'bmp',
  bmpInstance: '0A1B2C3D4E5F40718293A4B5C6D7E8F9',
  bmpSection: null,
  documentId: null,
  schedule,
  reach: {
    status: 'ok',
    dailyAmount: 2,
    unit: 'Stück',
    stock: 30,
    days: 15,
    countedOn: '2026-12-01',
    reachUntil: '2026-12-16',
    reorderBy: '2026-12-09',
  },
  createdAt: stamp,
  updatedAt: stamp,
}

export const asNeeded: Medication = {
  ...medication,
  id: 'm2',
  name: 'Schmerzmittel Beispiel',
  strength: '400 mg',
  reason: 'Kopfschmerzen',
  asNeeded: true,
  schedule: null,
  reach: { status: 'as_needed', dailyAmount: null, unit: null, stock: null, days: null, countedOn: null, reachUntil: null, reorderBy: null },
  source: 'manual',
  bmpInstance: null,
}

export const paused: Medication = { ...medication, id: 'm3', name: 'Pausiert Beispiel', status: 'paused', reach: null }

export const detail: MedicationDetail = {
  ...medication,
  schedules: [
    { ...schedule, id: 's1', morning: '1/2', evening: '1/2', label: '1/2-0-1/2-0', dailyAmount: 1, validFrom: '2026-01-12', validTo: '2026-06-01' },
    schedule,
  ],
}

export const plan: Plan = {
  person: { id: 'p1', displayName: 'Demo Kind', birthDate: '2018-05-01' },
  generatedAt: '2026-12-03T10:00:00Z',
  lastChangedAt: stamp,
  sections: [
    {
      key: 'regular',
      title: 'Dauermedikation',
      rows: [
        {
          medicationId: 'm1',
          name: 'Testpril Beispiel',
          ingredients: 'Testpril 5 mg',
          strength: '5 mg',
          form: 'Tabletten',
          morning: '1',
          midday: '0',
          evening: '1',
          night: '0',
          dosageText: null,
          weekday: null,
          unit: 'Stück',
          instructions: 'zum Frühstück',
          reason: 'Blutdruck',
        },
      ],
    },
    {
      key: 'as_needed',
      title: 'Bedarfsmedikation',
      rows: [
        {
          medicationId: 'm2',
          name: 'Schmerzmittel Beispiel',
          ingredients: null,
          strength: '400 mg',
          form: null,
          morning: null,
          midday: null,
          evening: null,
          night: null,
          dosageText: 'max. 3x täglich',
          weekday: null,
          unit: null,
          instructions: null,
          reason: 'Kopfschmerzen',
        },
      ],
    },
  ],
}

export function bmpParse(pagesScanned: number[], pageCount: number, captureId: string | null = null) {
  const missing = Array.from({ length: pageCount }, (_, i) => i + 1).filter((n) => !pagesScanned.includes(n))
  return {
    plan: {
      instanceId: 'C556E9F99632438786B100B8D96C0122',
      version: '028',
      language: 'de-DE',
      pageCount,
      pagesScanned,
      pagesMissing: missing,
      complete: missing.length === 0,
      patient: { givenName: 'Demo', familyName: 'Kind', birthDate: '2018-05-01', sex: 'W' },
      author: { name: 'Klinik Beispiel', street: null, postalCode: null, city: null, phone: null, email: null, printedAt: '2026-11-02T10:00:00' },
      parameters: null,
      sections: [
        {
          code: '412',
          title: 'Dauermedikation',
          items: [
            {
              kind: 'medication' as const,
              page: 1,
              sectionCode: '412',
              sectionTitle: 'Dauermedikation',
              pzn: '09900015',
              pznValid: true,
              name: null,
              formCode: null,
              form: null,
              ingredients: [],
              morning: '1',
              midday: null,
              evening: null,
              night: null,
              dosageText: null,
              weekday: null,
              unitCode: '1',
              unit: 'Stück',
              instructions: null,
              reason: 'Herz',
              note: null,
              text: null,
              asNeeded: false,
            },
          ],
        },
      ],
      warnings: [],
    },
    resolvedNames: { '09900015': 'Testpril Beispiel' },
    patientMatches: true,
    captureId,
  }
}

export const bmpCapture: Capture = {
  id: 'c1',
  personId: 'p1',
  documentId: null,
  module: 'medications',
  kind: 'medications.bmp',
  schemaVersion: 1,
  payload: {
    instance_id: 'C556E9F99632438786B100B8D96C0122',
    printed_at: '2026-11-02T10:00:00',
    author_name: 'Klinik Beispiel',
    patient_name: 'Demo Kind',
    pages_missing: [],
    allergies_text: null,
    notes: [],
    items: [
      { include: true, action: 'create', pzn: '09900015', name: 'Testpril Beispiel', name_source: 'pzn_cache', morning: '1', unit: 'Stück', section_title: 'Dauermedikation', page: 1 },
      { include: true, action: 'create', pzn: '09900023', name: null, name_source: null, morning: '0', evening: '1', unit: 'Stück', page: 2 },
    ],
  },
  checks: [
    { item: null, rule: 'pages_complete', status: 'ok', message: 'Alle Seiten des Plans gescannt', pageNo: null, bbox: null },
    { item: '/items/1/name', rule: 'name_required', status: 'fail', message: 'Name fehlt – einmal eingeben', pageNo: null, bbox: null },
  ],
  status: 'review',
  method: 'barcode',
  model: null,
  strategy: null,
  jobId: null,
  hasExtraction: false,
  confirmed: [],
  error: null,
  appliedRefs: null,
  appliedAt: null,
  createdAt: stamp,
  updatedAt: stamp,
}
