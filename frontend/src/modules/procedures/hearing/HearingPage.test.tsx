import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { jsonError, makeCapture, testPreview } from '@/core/capture/testData'
import { fakeDocument } from '@/core/documents/testData'
import { todayIso } from '@/core/format'
import { installFakeApi, type FakeHandler } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { Procedure } from '../api'
import type { HearingMeasurements, HearingPayload } from './types'

const examination = {
  id: 'hearing-exam',
  personId: 'p1',
  kind: 'function_test',
  title: 'Synthetische Hörmessung',
  bodyRegion: 'Ohren',
  performedOn: '2026-03-12',
  providerName: null,
  providerText: null,
  hearingAvailable: true,
  reports: [],
} satisfies Pick<Procedure, 'id' | 'personId' | 'kind' | 'title' | 'bodyRegion' | 'performedOn' | 'providerName' | 'providerText' | 'hearingAvailable' | 'reports'>
const detailPath = `/api/v1/procedures/${examination.id}`
const hearingPath = `${detailPath}/hearing`
const blank: HearingMeasurements = { audiogram: [], teoae: [], caloric: [], caloricSummary: null }
type Run = HearingMeasurements['caloric'][number]
type Teoae = HearingMeasurements['teoae'][number]
/** Stored values in the response shape: fields that were not recorded are `null`. */
const storedRun = (values: Pick<Run, 'ear' | 'temperatureC'> & Partial<Run>): Run =>
  ({ glpDegPerSecond: null, medium: null, direction: null, beats: null, timeS: null, ...values })
const storedTeoae = (values: Pick<Teoae, 'ear'> & Partial<Teoae>): Teoae =>
  ({ reproducibilityPct: null, snrDb: null, stabilityPct: null, peakDb: null, ...values })
const scan = fakeDocument({
  id: 'scan',
  kind: 'examination_report',
  title: 'Synthetischer Ausdruck',
  originalFilename: 'synthetisch.jpg',
  mime: 'image/jpeg',
  pageCount: 1,
  fileUrl: '/api/v1/documents/scan/file',
})
const report = { id: scan.id, label: scan.title, type: 'document' }
const aiOn = { localOnly: false, taskProviders: {}, effective: { extract: 'prov1', vision: 'prov1' }, tasks: [], visionOcr: false }
const aiOff = { ...aiOn, effective: { thea: null, extract: null, vision: null, images: null, ocr: null, chat: null } }
const suggestionPayload: HearingPayload = {
  performed_on: '2026-03-12',
  provider_name: 'HNO-Praxis Beispiel (fiktiv)',
  audiogram: [
    { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 15 },
    { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 20 },
  ],
  teoae: [{ ear: 'right', reproducibility_pct: 86, snr_db: 9.5 }],
  caloric: [{ ear: 'left', temperature_c: 44, glp_deg_per_second: -11.5 }],
}
const suggestion = (overrides: Record<string, unknown> = {}) =>
  makeCapture({ id: 'cap1', documentId: 'scan', module: 'procedures', kind: 'procedures.hearing', payload: suggestionPayload, checks: [], ...overrides })

/** The read button once it can be used (document loaded, AI settings known). */
async function readButton() {
  const button = await screen.findByRole('button', { name: 'Werte aus diesem Foto lesen' }, { timeout: 10000 })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

/** Hearing page of the examination with one linked photo. */
function hearingApi(overrides: Record<string, FakeHandler> = {}) {
  return installFakeApi({
    [`GET ${detailPath}`]: () => ({ ...examination, reports: [report] }),
    [`GET ${hearingPath}`]: () => blank,
    'GET /api/v1/documents/scan': () => scan,
    'GET /api/v1/ai/settings': () => aiOn,
    ...overrides,
  })
}

describe('hearing test: start with the photo', () => {
  it('creates the examination, uploads and links the photos and opens the hearing page', async () => {
    let linked = false
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: [], total: 0 }),
      'POST /api/v1/procedures': (call) => ({ ...examination, ...(call.body as object) }),
      'POST /api/v1/documents': () => ({ document: scan, duplicate: false }),
      [`POST ${detailPath}/reports`]: () => { linked = true; return { ...examination, reports: [report] } },
      [`GET ${detailPath}`]: () => ({ ...examination, reports: linked ? [report] : [] }),
      [`GET ${hearingPath}`]: () => blank,
      'GET /api/v1/documents/scan': () => scan,
      'GET /api/v1/ai/settings': () => aiOn,
    })
    const { router } = renderApp('/procedures?new=hearing')
    const start = await screen.findByRole('form', { name: 'Hörtest erfassen' }, { timeout: 10000 })
    expect(within(start).queryByLabelText('Körperregion')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Hörtest erfassen' })).not.toBeInTheDocument() // no special button in the list
    const date = within(start).getByLabelText('Datum der Untersuchung')
    expect(date).toHaveValue(todayIso())
    expect(within(start).getByRole('button', { name: 'Weiter' })).toBeDisabled()
    fireEvent.change(date, { target: { value: '2026-03-12' } })
    fireEvent.change(start.querySelector<HTMLInputElement>('input[type=file]')!, {
      target: { files: [new File(['synthetisch'], 'synthetisch.jpg', { type: 'image/jpeg' })] },
    })
    expect(within(start).getByText('synthetisch.jpg')).toBeInTheDocument()
    fireEvent.click(within(start).getByRole('button', { name: 'Weiter' }))

    expect(await screen.findByRole('img', { name: scan.title }, { timeout: 10000 })).toHaveAttribute('src', scan.fileUrl)
    expect(router.state.location.pathname).toBe(`/procedures/${examination.id}/hearing`)
    expect(router.state.location.search).toBe('')
    expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/procedures')?.body).toMatchObject({
      personId: 'p1', kind: 'function_test', title: 'Hör- und Gleichgewichtstests', bodyRegion: 'Ohren', performedOn: '2026-03-12',
    })
    const upload = api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/documents')
    expect(upload?.body).toMatch(/name="kind"\r?\n\r?\nexamination_report/)
    expect(upload?.body).toMatch(/name="document_date"\r?\n\r?\n2026-03-12/)
    expect(api.calls.find((call) => call.method === 'POST' && call.path === `${detailPath}/reports`)?.body).toEqual({ documentId: 'scan' })
    expect(await readButton()).toBeEnabled()
  })

  it('offers photos already in the record: the ones at the ear are ticked and linked without a new upload', async () => {
    const photo = (id: string, title: string, extra: Record<string, unknown> = {}) =>
      fakeDocument({ id, title, kind: 'other', mime: 'image/jpeg', pageCount: 1, documentDate: '2026-02-20', fileUrl: `/api/v1/documents/${id}/file`, ...extra })
    const atEar = photo('ear-photo', 'Synthetischer Ohrentest')
    const linkedElsewhere = photo('linked-photo', 'Synthetischer Ohrentest alt')
    const unrelated = photo('other-photo', 'Synthetisches Foto', { documentDate: '2026-03-01' })
    const invoice = fakeDocument({ id: 'invoice', kind: 'invoice', title: 'Synthetische Rechnung' })
    const earlier = { ...examination, id: 'earlier', imagingStudies: [], reports: [{ id: linkedElsewhere.id, label: linkedElsewhere.title, type: 'document' }] }
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: [earlier], total: 1 }),
      'GET /api/v1/documents': () => ({ items: [atEar, linkedElsewhere, unrelated, invoice], total: 4 }),
      'GET /api/v1/body/refs': (call) => ({ ids: call.query.get('body_area') === 'ear' ? [atEar.id, linkedElsewhere.id] : [] }),
      'POST /api/v1/procedures': (call) => ({ ...examination, ...(call.body as object) }),
      [`POST ${detailPath}/reports`]: () => ({ ...examination, reports: [{ id: atEar.id, label: atEar.title, type: 'document' }] }),
      [`GET ${detailPath}`]: () => ({ ...examination, reports: [{ id: atEar.id, label: atEar.title, type: 'document' }] }),
      [`GET ${hearingPath}`]: () => blank,
      'GET /api/v1/documents/ear-photo': () => atEar,
      'GET /api/v1/ai/settings': () => aiOn,
    })
    const { router } = renderApp('/procedures?new=hearing')
    const start = await screen.findByRole('form', { name: 'Hörtest erfassen' }, { timeout: 10000 })
    const record = await within(start).findByRole('group', { name: 'Schon in der Akte' }, { timeout: 10000 })
    expect(within(record).getByRole('checkbox', { name: /Synthetischer Ohrentest/ })).toBeChecked()
    expect(within(record).getAllByRole('checkbox')).toHaveLength(1) // the photo of the earlier examination stays out
    expect(within(start).getByLabelText('Datum der Untersuchung')).toHaveValue('2026-02-20')

    fireEvent.click(within(start).getByRole('button', { name: 'Andere Datei aus der Akte' }))
    const other = within(record).getByRole('checkbox', { name: /Synthetisches Foto/ })
    expect(other).not.toBeChecked()
    expect(within(record).queryByRole('checkbox', { name: /Rechnung/ })).not.toBeInTheDocument()
    fireEvent.click(other)
    fireEvent.click(other)
    fireEvent.click(within(start).getByRole('button', { name: 'Weiter' }))

    await waitFor(() => expect(router.state.location.pathname).toBe(`/procedures/${examination.id}/hearing`), { timeout: 10000 })
    expect(router.state.location.search).toBe('')
    expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/procedures')?.body).toMatchObject({ performedOn: '2026-02-20' })
    expect(api.calls.filter((call) => call.method === 'POST' && call.path === `${detailPath}/reports`).map((call) => call.body)).toEqual([{ documentId: atEar.id }])
    expect(api.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/documents')).toBe(false)
  })

  it('starts without a photo and saves the values typed into the one grid', async () => {
    let values = blank
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: [], total: 0 }),
      'POST /api/v1/procedures': () => examination,
      [`GET ${detailPath}`]: () => examination,
      [`GET ${hearingPath}`]: () => values,
      [`PUT ${hearingPath}`]: ({ body }) => { values = body as HearingMeasurements; return values },
      'GET /api/v1/ai/settings': () => aiOn,
    })
    const { router } = renderApp('/procedures?new=hearing')
    fireEvent.click(within(await screen.findByRole('form', { name: 'Hörtest erfassen' }, { timeout: 10000 })).getByRole('button', { name: 'Ohne Foto weiter' }))

    const editor = await screen.findByRole('form', { name: 'Messwerte bearbeiten' }, { timeout: 10000 })
    expect(router.state.location.search).toBe('?edit=1')
    expect(api.calls.some((call) => call.path === '/api/v1/documents' && call.method === 'POST')).toBe(false)
    expect(within(editor).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual(
      expect.arrayContaining(['Rechts Luft', 'Links Luft', 'Rechts Knochen', 'Links Knochen']),
    )
    const first = within(editor).getByLabelText('Rechtes Ohr, Luftleitung, 250 Hz')
    fireEvent.change(first, { target: { value: '0' } })
    fireEvent.keyDown(first, { key: 'Enter' })
    expect(within(editor).getByLabelText('Linkes Ohr, Luftleitung, 250 Hz')).toHaveFocus()
    fireEvent.change(within(editor).getByLabelText('Linkes Ohr, Knochenleitung, 750 Hz'), { target: { value: '17,5' } })

    // The phone switch keeps both sides mounted: the typed values survive "Foto" → "Werte".
    const view = screen.getByRole('group', { name: 'Ansicht' })
    fireEvent.click(within(view).getByRole('button', { name: 'Foto' }))
    expect(document.querySelector('.proc-hearing-workspace')).toHaveAttribute('data-view', 'photo')
    fireEvent.click(within(view).getByRole('button', { name: 'Werte' }))
    expect(within(editor).getByLabelText('Rechtes Ohr, Luftleitung, 250 Hz')).toHaveValue('0')

    const teoae = within(editor).getByText('TEOAE').closest('details')!
    expect(teoae).not.toHaveAttribute('open')
    fireEvent.click(within(teoae).getByText('TEOAE'))
    fireEvent.change(within(editor).getByLabelText('Linkes Ohr, Signal-Rausch-Abstand (dB)'), { target: { value: '−2,35' } })
    fireEvent.change(within(editor).getByLabelText('Rechtes Ohr, 30 °C, GLP (°/s)'), { target: { value: '-3,9' } })

    // Ranges as in the backend: the marked cell gets the focus and nothing is saved.
    const wrong = within(editor).getByLabelText('Rechtes Ohr, Knochenleitung, 4000 Hz')
    fireEvent.change(wrong, { target: { value: '200' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Speichern' }))
    expect(await within(editor).findByText('Bitte prüfe die markierten Messwerte.')).toBeInTheDocument()
    expect(wrong).toHaveAttribute('aria-invalid', 'true')
    await waitFor(() => expect(wrong).toHaveFocus())
    expect(api.calls.some((call) => call.method === 'PUT')).toBe(false)
    fireEvent.change(wrong, { target: { value: '' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Speichern' }))

    expect(await screen.findByRole('img', { name: 'Tonaudiogramm – Rechtes Ohr' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Kalorische Prüfung' })).toBeInTheDocument()
    expect(values).toEqual({
      audiogram: [
        { ear: 'right', conduction: 'air', frequencyHz: 250, dbHl: 0 },
        { ear: 'left', conduction: 'bone', frequencyHz: 750, dbHl: 17.5 },
      ],
      teoae: [storedTeoae({ ear: 'left', snrDb: -2.35 })],
      caloric: [storedRun({ ear: 'right', temperatureC: 30, glpDegPerSecond: -3.9 })],
      caloricSummary: null,
    })
  })

  it('adds a photo on the hearing page and links it to the examination', async () => {
    let linked = false
    const api = hearingApi({
      [`GET ${detailPath}`]: () => ({ ...examination, reports: linked ? [report] : [] }),
      'POST /api/v1/documents': () => ({ document: scan, duplicate: false }),
      [`POST ${detailPath}/reports`]: () => { linked = true; return { ...examination, reports: [report] } },
    })
    const { container } = renderApp(`/procedures/${examination.id}/hearing`)
    expect(await screen.findByText('Foto des Ausdrucks hinzufügen', {}, { timeout: 10000 })).toBeInTheDocument()
    fireEvent.change(container.querySelector<HTMLInputElement>('.proc-hearing-photo-pane input[type=file]')!, {
      target: { files: [new File(['synthetisch'], 'synthetisch.jpg', { type: 'image/jpeg' })] },
    })
    expect(await screen.findByRole('img', { name: scan.title })).toBeInTheDocument()
    const upload = api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/documents')
    expect(upload?.body).toMatch(/name="person_id"\r?\n\r?\np1/)
    expect(upload?.body).toMatch(/name="kind"\r?\n\r?\nexamination_report/)
    expect(api.calls.find((call) => call.path === `${detailPath}/reports` && call.method === 'POST')?.body).toEqual({ documentId: 'scan' })
    expect(screen.getByRole('link', { name: 'Original öffnen' })).toHaveAttribute('href', '/documents/scan')
  })

  it('takes a photo filed under Dokumente before instead of uploading it again', async () => {
    let linked = false
    const filed = { ...scan, kind: 'other', documentDate: '2026-02-20' }
    const api = hearingApi({
      [`GET ${detailPath}`]: () => ({ ...examination, reports: linked ? [report] : [] }),
      'GET /api/v1/procedures': () => ({ items: [{ ...examination, imagingStudies: [], reports: linked ? [report] : [] }], total: 1 }),
      'GET /api/v1/documents': () => ({ items: [filed], total: 1 }),
      'GET /api/v1/body/refs': (call) => ({ ids: call.query.get('body_area') === 'ear' ? [scan.id] : [] }),
      [`POST ${detailPath}/reports`]: () => { linked = true; return { ...examination, reports: [report] } },
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    const record = await screen.findByRole('group', { name: 'Schon in der Akte' }, { timeout: 10000 })
    expect(within(record).getByRole('checkbox', { name: new RegExp(scan.title) })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Foto übernehmen' }))

    expect(await screen.findByRole('img', { name: scan.title }, { timeout: 10000 })).toBeInTheDocument()
    expect(api.calls.filter((call) => call.path === `${detailPath}/reports` && call.method === 'POST').map((call) => call.body)).toEqual([{ documentId: 'scan' }])
    expect(api.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/documents')).toBe(false)
    // Once linked, the photo is no longer offered: nothing else in the record to take.
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Aus der Akte' })).not.toBeInTheDocument())
  })
})

describe('hearing test: caloric table and TEOAE details', () => {
  it('records the caloric table row by row as printed and the TEOAE stability and peak', async () => {
    let values = blank
    const api = hearingApi({
      [`GET ${detailPath}`]: () => examination,
      [`GET ${hearingPath}`]: () => values,
      [`PUT ${hearingPath}`]: ({ body }) => { values = body as HearingMeasurements; return values },
    })
    renderApp(`/procedures/${examination.id}/hearing?edit=1`)
    const editor = await screen.findByRole('form', { name: 'Messwerte bearbeiten' }, { timeout: 10000 })
    const caloric = within(editor).getByText('Kalorische Prüfung', { selector: '.proc-hearing-fold-title' }).closest('details')!
    expect(caloric).not.toHaveAttribute('open')
    fireEvent.click(within(caloric).getByText('Kalorische Prüfung', { selector: '.proc-hearing-fold-title' }))
    expect(within(caloric).getAllByRole('columnheader').map((cell) => cell.textContent)).toEqual(['Richtung', 'Schlagzahl', 'GLP °/s', 't s'])
    expect(within(caloric).getAllByRole('rowheader').map((cell) => cell.textContent)).toEqual([
      'Spontannystagmus SPN', '44 °C Rechts', '44 °C Links', '30 °C Links', '30 °C Rechts', 'Seitendifferenz SD %', 'Richtungsüberwiegen RU',
    ])
    const type = (label: string, value: string) => fireEvent.change(within(editor).getByLabelText(label), { target: { value } })

    type('Spontannystagmus, Richtung (R/L)', 'l')
    type('Spontannystagmus, Schlagzahl', '4')
    type('Spontannystagmus, GLP (°/s)', '−1,5')
    // Enter follows the printed table: from the end of the SPN row to the first run, from "RU" to the printed line.
    fireEvent.keyDown(within(editor).getByLabelText('Spontannystagmus, t (s)'), { key: 'Enter' })
    expect(within(editor).getByLabelText('Rechtes Ohr, 44 °C, Richtung (R/L)')).toHaveFocus()
    type('Rechtes Ohr, 44 °C, Richtung (R/L)', 'R')
    type('Rechtes Ohr, 44 °C, Schlagzahl', '41')
    type('Rechtes Ohr, 44 °C, GLP (°/s)', '16,5')
    type('Rechtes Ohr, 44 °C, t (s)', '92')
    type('Linkes Ohr, 44 °C, Richtung (R/L)', 'x')
    type('Linkes Ohr, 30 °C, Schlagzahl', '12,5')
    type('Seitendifferenz (%), GLP', '11,2')
    fireEvent.keyDown(within(editor).getByLabelText('Richtungsüberwiegen (%), t'), { key: 'Enter' })
    expect(within(editor).getByLabelText('Spontannystagmus')).toHaveFocus()
    fireEvent.change(within(editor).getByLabelText('Spontannystagmus'), { target: { value: 'no' } })
    fireEvent.change(within(editor).getByLabelText('Reizmedium'), { target: { value: 'air' } })

    fireEvent.click(within(editor).getByText('TEOAE'))
    type('Rechtes Ohr, Stabilität (%)', '93')
    type('Linkes Ohr, Peak (dB)', '79,5')
    type('Linkes Ohr, Stabilität (%)', '120')

    // A direction that is not R/L, a fraction as beat count and a percentage above 100 are marked; nothing is saved.
    fireEvent.click(within(editor).getByRole('button', { name: 'Speichern' }))
    expect(await within(editor).findByText('Bitte prüfe die markierten Messwerte.')).toBeInTheDocument()
    for (const label of ['Linkes Ohr, Stabilität (%)', 'Linkes Ohr, 44 °C, Richtung (R/L)', 'Linkes Ohr, 30 °C, Schlagzahl']) {
      expect(within(editor).getByLabelText(label)).toHaveAttribute('aria-invalid', 'true')
    }
    await waitFor(() => expect(within(editor).getByLabelText('Linkes Ohr, Stabilität (%)')).toHaveFocus())
    expect(api.calls.some((call) => call.method === 'PUT')).toBe(false)
    type('Linkes Ohr, Stabilität (%)', '')
    type('Linkes Ohr, 44 °C, Richtung (R/L)', 'links')
    type('Linkes Ohr, 30 °C, Schlagzahl', '-12')
    fireEvent.click(within(editor).getByRole('button', { name: 'Speichern' }))

    expect(await screen.findByRole('img', { name: 'Kalorische Prüfung' }, { timeout: 10000 })).toBeInTheDocument()
    expect(values).toEqual({
      audiogram: [],
      teoae: [storedTeoae({ ear: 'right', stabilityPct: 93 }), storedTeoae({ ear: 'left', peakDb: 79.5 })],
      caloric: [
        storedRun({ ear: 'right', temperatureC: 44, medium: 'air', direction: 'right', beats: 41, glpDegPerSecond: 16.5, timeS: 92 }),
        storedRun({ ear: 'left', temperatureC: 30, medium: 'air', beats: -12 }),
        storedRun({ ear: 'left', temperatureC: 44, medium: 'air', direction: 'left' }),
      ],
      caloricSummary: {
        spontaneous: { direction: 'left', beats: 4, glpDegPerSecond: -1.5, timeS: null, considered: false },
        sideDifference: { beats: null, glp: 11.2, timeS: null },
        directionalPreponderance: null,
      },
    })
    // The read-only values follow the printout as well; the printed line stays a line.
    expect(screen.getByText('Spontannystagmus: nicht berücksichtigt')).toBeInTheDocument()
    expect(screen.getByRole('rowheader', { name: 'Seitendifferenz (%)' })).toBeInTheDocument()
    expect(screen.getByRole('rowheader', { name: 'Stabilität (%)' })).toBeInTheDocument()
  })

  it('shows the caloric columns, summary rows and TEOAE details of a suggestion in AI style and applies them', async () => {
    const caloricPayload: HearingPayload = {
      performed_on: '2026-03-12',
      provider_name: null,
      audiogram: [],
      teoae: [{ ear: 'left', reproducibility_pct: null, snr_db: null, stability_pct: 88, peak_db: 79 }],
      caloric: [
        { ear: 'right', temperature_c: 44, medium: 'air', direction: 'right', beats: 41, glp_deg_per_second: 16.5, time_s: 92 },
        { ear: 'left', temperature_c: 30, medium: 'air', direction: 'right', beats: 33, glp_deg_per_second: 12, time_s: 78 },
      ],
      caloric_summary: { spontaneous: { direction: 'left', beats: 4, considered: false }, directional_preponderance: { glp: 9.5 } },
    }
    let applied = false
    const api = hearingApi({
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && !applied ? [suggestion({ payload: caloricPayload })] : [], total: 0 }),
      'PUT /api/v1/capture/cap1/payload': (call) => suggestion({ payload: (call.body as { payload: unknown }).payload }),
      'POST /api/v1/capture/cap1/apply': () => { applied = true; return suggestion({ status: 'applied' }) },
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    const form = await screen.findByRole('form', { name: 'Vorschlag prüfen' }, { timeout: 10000 })
    // Both sections open by themselves because values arrived in them.
    expect(within(form).getByText('Kalorische Prüfung', { selector: '.proc-hearing-fold-title' }).closest('details')).toHaveAttribute('open')
    expect(within(form).getByText('TEOAE').closest('details')).toHaveAttribute('open')
    expect(form.querySelectorAll('.field.is-ki')).toHaveLength(15)
    expect(within(form).getByLabelText('Rechtes Ohr, 44 °C, Richtung (R/L)')).toHaveValue('R')
    expect(within(form).getByLabelText('Linkes Ohr, 30 °C, t (s)')).toHaveValue('78')
    expect(within(form).getByLabelText('Richtungsüberwiegen (%), GLP')).toHaveValue('9,5')
    expect(within(form).getByLabelText('Linkes Ohr, Peak (dB)')).toHaveValue('79')
    const considered = within(form).getByLabelText('Spontannystagmus')
    expect(considered).toHaveValue('no')
    expect(considered.closest('.field')).toHaveClass('is-ki')
    expect(within(form).getByLabelText('Reizmedium')).toHaveValue('air')

    const beats = within(form).getByLabelText('Linkes Ohr, 30 °C, Schlagzahl')
    fireEvent.change(beats, { target: { value: '-33' } })
    expect(beats.closest('.field')).not.toHaveClass('is-ki')
    fireEvent.click(within(form).getByRole('button', { name: 'Übernehmen' }))

    await waitFor(() => expect(api.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/capture/cap1/apply')).toBe(true), { timeout: 10000 })
    const save = api.calls.find((call) => call.method === 'PUT' && call.path === '/api/v1/capture/cap1/payload')
    expect((save?.body as { payload: HearingPayload }).payload).toEqual({
      performed_on: '2026-03-12',
      provider_name: null,
      audiogram: [],
      teoae: [{ ear: 'left', reproducibility_pct: null, snr_db: null, stability_pct: 88, peak_db: 79 }],
      caloric: [
        { ear: 'right', temperature_c: 44, medium: 'air', direction: 'right', beats: 41, glp_deg_per_second: 16.5, time_s: 92 },
        { ear: 'left', temperature_c: 30, medium: 'air', direction: 'right', beats: -33, glp_deg_per_second: 12, time_s: 78 },
      ],
      caloric_summary: { spontaneous: { direction: 'left', beats: 4, considered: false }, directional_preponderance: { glp: 9.5 } },
    })
  })
})

describe('hearing test: let the app read the photo', () => {
  it('starts the extraction for the shown photo and confirms the egress preview when the server asks for it', async () => {
    const extractBodies: unknown[] = []
    let read = false
    const api = hearingApi({
      'POST /api/v1/capture/extract': (call) => {
        extractBodies.push(call.body)
        if (!(call.body as { previewId?: string }).previewId) return jsonError(428, 'preview_required')
        return suggestion({ status: 'extracting', payload: {}, hasExtraction: false })
      },
      'POST /api/v1/capture/extract/preview': () => ({ preview: testPreview, strategy: 'vision', pages: 1 }),
      'GET /api/v1/capture/cap1': () => { read = true; return suggestion() },
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && read ? [suggestion()] : [], total: 0 }),
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    fireEvent.click(await readButton())
    const dialog = await screen.findByTestId('egress-preview')
    expect(dialog).toHaveTextContent('Cloud Test')
    expect(extractBodies).toEqual([{ documentId: 'scan', kind: 'procedures.hearing' }])
    fireEvent.click(await screen.findByRole('button', { name: 'Senden' }))

    const form = await screen.findByRole('form', { name: 'Vorschlag prüfen' })
    expect(extractBodies[1]).toEqual({ documentId: 'scan', kind: 'procedures.hearing', previewId: 'pv1', previewSha256: testPreview.sha256 })
    expect(api.calls.find((call) => call.path === '/api/v1/capture/extract/preview')?.body).toEqual({ documentId: 'scan', kind: 'procedures.hearing' })
    expect(within(form).getByText('Vorschlag aus Foto 1 · bitte mit dem Foto vergleichen')).toBeInTheDocument()
    expect(within(form).getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz')).toHaveValue('15')
  })

  it('opened by Thea with ?lesen=1, it starts reading the shown photo once (cloud: after the preview)', async () => {
    const extractBodies: unknown[] = []
    hearingApi({
      'POST /api/v1/capture/extract': (call) => {
        extractBodies.push(call.body)
        if (!(call.body as { previewId?: string }).previewId) return jsonError(428, 'preview_required')
        return suggestion({ status: 'extracting', payload: {}, hasExtraction: false })
      },
      'POST /api/v1/capture/extract/preview': () => ({ preview: testPreview, strategy: 'vision', pages: 1 }),
      'GET /api/v1/capture/cap1': () => suggestion({ status: 'extracting', payload: {}, hasExtraction: false }),
    })
    const { router } = renderApp(`/procedures/${examination.id}/hearing?lesen=1`)
    fireEvent.click(await within(await screen.findByTestId('egress-preview').then((d) => d.closest('dialog')!)).findByRole('button', { name: 'Senden' }))
    await waitFor(() => expect(extractBodies).toHaveLength(2))
    expect(extractBodies[0]).toEqual({ documentId: 'scan', kind: 'procedures.hearing' })
    expect(router.state.location.search).toBe('')
  })

  it('shows a waiting suggestion in AI style; an edited cell loses it; "Übernehmen" saves, then applies', async () => {
    let stored = blank
    let applied = false
    const api = hearingApi({
      [`GET ${hearingPath}`]: () => stored,
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && !applied ? [suggestion()] : [], total: 0 }),
      'PUT /api/v1/capture/cap1/payload': (call) => suggestion({ payload: (call.body as { payload: unknown }).payload }),
      'POST /api/v1/capture/cap1/apply': () => {
        applied = true
        stored = {
          audiogram: [
            { ear: 'right', conduction: 'air', frequencyHz: 1000, dbHl: 20 },
            { ear: 'left', conduction: 'bone', frequencyHz: 2000, dbHl: 20 },
          ],
          teoae: [storedTeoae({ ear: 'right', reproducibilityPct: 86, snrDb: 9.5 })],
          caloric: [storedRun({ ear: 'left', temperatureC: 44, glpDegPerSecond: -11.5 })],
          caloricSummary: null,
        }
        return suggestion({ status: 'applied' })
      },
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    const form = await screen.findByRole('form', { name: 'Vorschlag prüfen' }, { timeout: 10000 })
    expect(within(form).getByText('Vorschlag aus Foto 1 · bitte mit dem Foto vergleichen')).toBeInTheDocument()
    expect(form.querySelectorAll('.field.is-ki')).toHaveLength(5)
    const edited = within(form).getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz')
    expect(edited.closest('.field')).toHaveClass('is-ki')
    expect(edited).toHaveAccessibleDescription('KI-Vorschlag aus dem Foto')
    fireEvent.change(edited, { target: { value: '20' } })
    expect(edited.closest('.field')).not.toHaveClass('is-ki')
    expect(within(form).getByLabelText('Linkes Ohr, Knochenleitung, 2000 Hz').closest('.field')).toHaveClass('is-ki')
    expect(api.calls.some((call) => call.path.startsWith('/api/v1/capture/cap1/'))).toBe(false)

    fireEvent.click(within(form).getByRole('button', { name: 'Übernehmen' }))
    expect(await screen.findByRole('img', { name: 'Tonaudiogramm – Rechtes Ohr' }, { timeout: 10000 })).toBeInTheDocument()
    const save = api.calls.findIndex((call) => call.method === 'PUT' && call.path === '/api/v1/capture/cap1/payload')
    const apply = api.calls.findIndex((call) => call.method === 'POST' && call.path === '/api/v1/capture/cap1/apply')
    expect(save).toBeGreaterThanOrEqual(0)
    expect(apply).toBeGreaterThan(save)
    expect((api.calls[save].body as { payload: HearingPayload }).payload).toEqual({
      performed_on: '2026-03-12',
      provider_name: 'HNO-Praxis Beispiel (fiktiv)',
      audiogram: [
        { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 20 },
        { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 20 },
      ],
      teoae: [{ ear: 'right', reproducibility_pct: 86, snr_db: 9.5 }],
      caloric: [{ ear: 'left', temperature_c: 44, glp_deg_per_second: -11.5 }],
    })
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Vorschlag prüfen' })).not.toBeInTheDocument())
  })

  it('marks thresholds read off the chart beside the photo and keeps the mark for unchanged ones when applying', async () => {
    const chartPayload: HearingPayload = {
      performed_on: '2026-03-12',
      provider_name: null,
      audiogram: [
        { ear: 'right', conduction: 'air', frequency_hz: 500, db_hl: 20, from_chart: true },
        { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 25, from_chart: true },
      ],
      teoae: [],
      caloric: [],
    }
    let applied = false
    const api = hearingApi({
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && !applied ? [suggestion({ payload: chartPayload })] : [], total: 0 }),
      'PUT /api/v1/capture/cap1/payload': (call) => suggestion({ payload: (call.body as { payload: unknown }).payload }),
      'POST /api/v1/capture/cap1/apply': () => {
        applied = true
        return suggestion({ status: 'applied' })
      },
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    const form = await screen.findByRole('form', { name: 'Vorschlag prüfen' }, { timeout: 10000 })
    expect(within(form).getByText('2 Werte sind nicht als Zahl gedruckt, sondern aus der Kurve abgelesen – bitte jeden mit dem Foto vergleichen.')).toBeInTheDocument()
    const changed = within(form).getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz')
    expect(changed).toHaveAccessibleDescription('KI-Vorschlag aus dem Foto Aus der Kurve abgelesen – bitte mit dem Foto vergleichen')
    fireEvent.change(changed, { target: { value: '30' } })
    expect(changed.closest('.field')).not.toHaveAttribute('data-chart')
    expect(within(form).getByLabelText('Rechtes Ohr, Luftleitung, 500 Hz').closest('.field')).toHaveAttribute('data-chart', 'true')

    fireEvent.click(within(form).getByRole('button', { name: 'Übernehmen' }))
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/capture/cap1/apply')).toBe(true))
    const save = api.calls.find((call) => call.method === 'PUT' && call.path === '/api/v1/capture/cap1/payload')
    expect((save?.body as { payload: HearingPayload }).payload.audiogram).toEqual([
      { ear: 'right', conduction: 'air', frequency_hz: 500, db_hl: 20, from_chart: true },
      { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 30 },
    ])
  })

  it('offers the date printed on the photo when it differs from the examination', async () => {
    const api = hearingApi({
      'GET /api/v1/capture': (call) => ({
        items: call.query.get('status') === 'review' ? [suggestion({ payload: { ...suggestionPayload, performed_on: '2026-03-10' } })] : [],
        total: 0,
      }),
      [`PATCH ${detailPath}`]: (call) => ({ ...examination, ...(call.body as object), reports: [report] }),
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    expect(await screen.findByText('Auf dem Foto steht das Datum 10.03.2026, die Untersuchung hat 12.03.2026.', {}, { timeout: 10000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Datum vom Foto übernehmen' }))
    await waitFor(() => expect(api.calls.find((call) => call.method === 'PATCH')?.body).toEqual({ performedOn: '2026-03-10' }))
  })

  it('discards a suggestion without writing values', async () => {
    let discarded = false
    const api = hearingApi({
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && !discarded ? [suggestion()] : [], total: 0 }),
      'POST /api/v1/capture/cap1/discard': () => { discarded = true; return suggestion({ status: 'discarded' }) },
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    const form = await screen.findByRole('form', { name: 'Vorschlag prüfen' }, { timeout: 10000 })
    fireEvent.click(within(form).getByRole('button', { name: 'Verwerfen' }))
    expect(await screen.findByText('Noch keine Messwerte')).toBeInTheDocument()
    expect(api.calls.some((call) => call.path === '/api/v1/capture/cap1/apply' || call.path === '/api/v1/capture/cap1/payload')).toBe(false)
  })

  it('asks before a finished suggestion replaces unsaved manual entries', async () => {
    let read = false
    hearingApi({
      'POST /api/v1/capture/extract': () => suggestion({ status: 'extracting', payload: {} }),
      'GET /api/v1/capture/cap1': () => { read = true; return suggestion() },
      'GET /api/v1/capture': (call) => ({ items: call.query.get('status') === 'review' && read ? [suggestion()] : [], total: 0 }),
    })
    renderApp(`/procedures/${examination.id}/hearing?edit=1`)
    const editor = await screen.findByRole('form', { name: 'Messwerte bearbeiten' }, { timeout: 10000 })
    fireEvent.change(within(editor).getByLabelText('Rechtes Ohr, Luftleitung, 500 Hz'), { target: { value: '25' } })
    fireEvent.click(await readButton())

    expect(await screen.findByText('Die Werte aus Foto 1 sind gelesen.')).toBeInTheDocument()
    expect(within(editor).getByLabelText('Rechtes Ohr, Luftleitung, 500 Hz')).toHaveValue('25')
    fireEvent.click(screen.getByRole('button', { name: 'Vorschlag anzeigen' }))
    const dialog = await screen.findByRole('dialog', { name: 'Eingaben verwerfen?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Weiter bearbeiten' }))
    expect(screen.getByRole('form', { name: 'Messwerte bearbeiten' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Vorschlag anzeigen' }))
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Eingaben verwerfen?' })).getByRole('button', { name: 'Verwerfen und Vorschlag zeigen' }))
    expect(await screen.findByRole('form', { name: 'Vorschlag prüfen' })).toBeInTheDocument()
  })

  it('explains a missing AI provider in one line instead of offering the read button', async () => {
    hearingApi({ 'GET /api/v1/ai/settings': () => aiOff })
    renderApp(`/procedures/${examination.id}/hearing`)
    expect(await screen.findByText(/Zum Lesen der Werte braucht es einen KI-Anbieter\./, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'KI einrichten' })).toHaveAttribute('href', '/settings?tab=module-ai')
    expect(screen.queryByRole('button', { name: 'Werte aus diesem Foto lesen' })).not.toBeInTheDocument()
  })

  it('shows a failed reading calmly on the photo', async () => {
    hearingApi({
      'POST /api/v1/capture/extract': () => suggestion({ status: 'extracting', payload: {} }),
      'GET /api/v1/capture/cap1': () => suggestion({ status: 'error', error: 'provider_timeout', payload: {} }),
    })
    renderApp(`/procedures/${examination.id}/hearing`)
    fireEvent.click(await readButton())
    expect(await screen.findByText('Lesen hat nicht geklappt: Zeitüberschreitung beim KI-Anbieter.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Noch einmal lesen' })).toBeEnabled()
  })
})
