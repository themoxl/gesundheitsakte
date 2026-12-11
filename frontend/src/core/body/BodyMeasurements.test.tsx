import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeHandler } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { TimelineEvent } from '@/core/timeline/api'
import type { BodyMeasurement, BodyMeasurementGroup } from './api'
import { sparkPoints } from './BodyMeasurements'
import { makeOverview } from './figure/overview.fixture'

/** Invented values, nobody's results. */
function value(code: string, name: string, extra: Partial<BodyMeasurement> = {}): BodyMeasurement {
  return {
    code, name, value: 1, comparator: null, valueText: null, unit: 'U/L', decimals: 0, at: '2026-03-02T12:00:00Z', precision: 'date',
    refLow: null, refHigh: null, refText: null, refComparator: null, out: null, url: `/labs/${code}`, series: [], ...extra,
  }
}

const days = (values: number[], year = 2025) => values.map((v, i) => ({ at: `${year}-0${i + 1}-15T12:00:00Z`, value: v }))

const LIVER: BodyMeasurementGroup = {
  id: 'labs:leber', module: 'labs', key: 'leber', label: null, url: '/labs',
  items: [
    value('alt', 'GPT (ALT)', { value: 58, refHigh: 35, refComparator: '<', refText: '< 35', out: 'H', series: days([22, 31, 44, 58]) }),
    value('alp', 'Alkalische Phosphatase', { value: 68, refLow: 35, refHigh: 105, series: days([68]) }),
    value('bilirubin_total', 'Bilirubin gesamt', { value: 0.6, decimals: 2, unit: 'mg/dL', refHigh: 1.2, refComparator: '<', series: days([0.7, 0.6]) }),
    value('tsh', 'TSH', { value: 0.5, comparator: '<', decimals: 1, unit: 'm[IU]/L', refLow: 0.4, refHigh: 4, out: 'L' }),
    value('hbsag', 'HBs-Antigen', { value: null, valueText: 'negativ', unit: null, refText: 'negativ' }),
  ],
}
const HEART: BodyMeasurementGroup = {
  id: 'vitals:cardiovascular', module: 'vitals', key: 'cardiovascular', label: 'Herz & Gefäße', url: '/vitals',
  items: [
    value('bp_systolic', 'Blutdruck systolisch', { value: 128, unit: 'mmHg', at: '2026-12-08T12:23:00Z', precision: 'datetime', url: '/vitals/bp', series: days([124, 131, 128], 2026) }),
    value('heart_rate', 'Puls', { value: 65, unit: '/min', at: '2026-12-08T12:25:00Z', precision: 'datetime', url: '/vitals/pulse' }),
  ],
}
const DIAGNOSIS: TimelineEvent = {
  id: 'conditions:condition:c1', personId: 'p1', module: 'conditions', kind: 'condition', at: '2025-03-04T12:00:00Z', precision: 'date',
  title: 'Fettleber (Demo)', tags: [], ref: null, color: null, end: null, icon: null, summary: null, url: null,
}

function install(measurements: FakeHandler, entries: TimelineEvent[] = []) {
  const api = installFakeApi({
    'GET /api/v1/body/overview': () => ({ ...makeOverview({ liver: entries.length }), systems: [{ id: 'cardiovascular', label: 'Herz & Gefäße', count: 0, measurements: 3 }], unassigned: 1 }),
    'GET /api/v1/timeline': () => ({ items: entries }),
    'GET /api/v1/body/measurements': measurements,
  })
  return { api, asked: () => api.calls.filter((call) => call.path === '/api/v1/body/measurements').map((call) => Object.fromEntries(call.query)) }
}
const selection = () => within(screen.getByRole('complementary', { name: 'Auswahl' }))
const row = (table: HTMLElement, name: RegExp) => within(within(table).getByRole('rowheader', { name }).closest('tr')!)

describe('measurements at a body part', () => {
  it('lists lab values by panel with value, reference, history and date, formatted like the lab matrix', async () => {
    const { asked } = install(() => [LIVER], [DIAGNOSIS])
    renderApp('/body?layer=organs&area=liver')
    const section = within(await screen.findByRole('region', { name: 'Laborwerte · Leber & Galle' }))
    // The same areas as the entries are asked for, and no side.
    expect(asked()).toEqual([{ person_id: 'p1', body_area: 'liver' }])
    expect(selection().getByText('1 Eintrag · 5 Messwerte')).toBeVisible()
    // After the kinds of record, with the way into the module.
    expect(selection().getAllByRole('region').map((group) => group.getAttribute('aria-label'))).toEqual(['Diagnosen', 'Laborwerte · Leber & Galle'])
    expect(section.getByRole('link', { name: 'aus Labor' })).toHaveAttribute('href', '/labs')

    const table = section.getByRole('table')
    expect(within(table).getAllByRole('columnheader').map((head) => head.textContent)).toEqual(['Messwert', 'Zuletzt', 'Referenz', 'Verlauf', 'Datum'])
    expect(within(table).getAllByRole('rowheader').map((head) => head.textContent)).toEqual(['GPT (ALT)', 'Alkalische Phosphatase', 'Bilirubin gesamt', 'TSH', 'HBs-Antigen'])

    // Outside the reference recorded with the value: the marker of the lab matrix and its wording, no judgement.
    const alt = row(table, /GPT/)
    const [altValue, altReference, altHistory, altDate] = alt.getAllByRole('cell')
    expect(alt.getByRole('link', { name: 'GPT (ALT)' })).toHaveAttribute('href', '/labs/alt')
    expect(altValue).toHaveTextContent('58 U/L↑ über dem Referenzbereich des Labors')
    expect(altValue.closest('tr')).toHaveAttribute('data-out')
    expect(altReference).toHaveTextContent('< 35')
    expect(within(altHistory).getByRole('img')).toHaveAccessibleName('Verlauf GPT (ALT): 4 Werte vom 15.01.2025 bis 15.04.2025, zwischen 22 und 58 U/L')
    expect(altDate).toHaveTextContent('02.03.2026')

    // Inside the reference a value is plain. One value is no history.
    const alp = row(table, /Alkalische/)
    expect(alp.getAllByRole('cell')[0].textContent).toBe('68 U/L')
    expect(alp.getAllByRole('cell')[0].closest('tr')).not.toHaveAttribute('data-out')
    expect(alp.getAllByRole('cell')[1]).toHaveTextContent('35–105')
    expect(alp.queryByRole('img')).not.toBeInTheDocument()

    // Decimals as given, the unit of the labs module instead of UCUM, comparators and text results as recorded.
    expect(row(table, /Bilirubin/).getAllByRole('cell')[0].textContent).toBe('0,60 mg/dL')
    const tsh = row(table, /TSH/).getAllByRole('cell')
    expect(tsh[0]).toHaveTextContent('<0,5 mU/l↓ unter dem Referenzbereich des Labors')
    expect(tsh[1]).toHaveTextContent('0,4–4,0')
    const text = row(table, /HBs/).getAllByRole('cell')
    expect(text[0].textContent).toBe('negativ')
    expect(text[1]).toHaveTextContent('negativ')

    expect(section.getByText('Je Laborwert der letzte geprüfte Wert. Der Verlauf zeigt die letzten Werte, höchstens acht.')).toBeVisible()
    expect(screen.getByRole('complementary', { name: 'Auswahl' }).textContent).not.toMatch(/normal|zu hoch|zu niedrig|auffällig|erhöht|erniedrigt|kritisch/i)
  })

  it('lists vital signs by organ system without a reference and says what value and line are', async () => {
    const { asked } = install(() => [HEART])
    renderApp('/body?system=cardiovascular')
    const section = within(await screen.findByRole('region', { name: 'Vitalwerte · Herz & Gefäße' }))
    expect(asked()).toEqual([{ person_id: 'p1', body_system: 'cardiovascular' }])
    expect(selection().getByText('Keine Einträge · 2 Messwerte')).toBeVisible()
    // Measurements are something to show: no "nothing here" beside them.
    expect(selection().queryByText(/Keine Einträge zu/)).not.toBeInTheDocument()
    expect(section.getByRole('link', { name: 'aus Vitalwerte & Herz' })).toHaveAttribute('href', '/vitals')

    const table = section.getByRole('table')
    expect(within(table).getAllByRole('columnheader').map((head) => head.textContent)).toEqual(['Messwert', 'Zuletzt', 'Verlauf', 'Datum'])
    const pressure = row(table, /systolisch/)
    const [latest, history, date] = pressure.getAllByRole('cell')
    expect(pressure.getByRole('link', { name: 'Blutdruck systolisch' })).toHaveAttribute('href', '/vitals/bp')
    expect(latest.textContent).toBe('128 mmHg')
    expect(within(history).getByRole('img')).toHaveAccessibleName('Verlauf Blutdruck systolisch: Tagesmittel an 3 Tagen vom 15.01.2026 bis 15.03.2026, zwischen 124 und 131 mmHg')
    // Date and time of the measurement.
    expect(date.textContent).toMatch(/^08\.12\.2026, \d\d:\d\d$/)
    expect(row(table, /Puls/).getAllByRole('cell')[0].textContent).toBe('65 /min')
    expect(section.getByText('Der Wert ist die letzte Messung. Der Verlauf zeigt Tagesmittel der letzten 30 Tage.')).toBeVisible()
  })

  it('says once per kind what value and line are', async () => {
    const kidney: BodyMeasurementGroup = { ...LIVER, id: 'labs:niere', key: 'niere', items: [value('creatinine', 'Kreatinin')] }
    install(() => [kidney, LIVER, HEART])
    renderApp('/body?area=abdomen')
    await screen.findByRole('region', { name: 'Laborwerte · Leber & Galle' })
    expect(screen.getAllByText(/Je Laborwert der letzte geprüfte Wert/)).toHaveLength(1)
    expect(within(screen.getByRole('region', { name: 'Laborwerte · Leber & Galle' })).getByText(/Je Laborwert der letzte geprüfte Wert/)).toBeVisible()
    expect(screen.getAllByText(/Der Wert ist die letzte Messung/)).toHaveLength(1)
  })

  it('shows nothing for a part without measurements and never holds up the entries', async () => {
    install(() => [], [DIAGNOSIS])
    const { unmount } = renderApp('/body?layer=organs&area=liver')
    expect(await screen.findByRole('button', { name: /Fettleber \(Demo\)/ })).toBeVisible()
    expect(selection().getByText('1 Eintrag', { selector: 'p' })).toBeVisible()
    expect(selection().getAllByRole('region').map((group) => group.getAttribute('aria-label'))).toEqual(['Diagnosen'])
    expect(selection().queryByRole('table')).not.toBeInTheDocument()
    unmount()

    // Neither entries nor measurements: the one empty state.
    install(() => [])
    renderApp('/body?layer=organs&area=liver')
    expect(await screen.findByText('Keine Einträge zu Leber.')).toBeVisible()
  })

  it('lists the entries when the measurements cannot be loaded, and says so', async () => {
    install(() => new Response(JSON.stringify({ detail: 'Not allowed' }), { status: 403, headers: { 'Content-Type': 'application/json' } }), [DIAGNOSIS])
    renderApp('/body?layer=organs&area=liver')
    expect(await screen.findByRole('button', { name: /Fettleber \(Demo\)/ })).toBeVisible()
    expect(await selection().findByRole('alert')).toHaveTextContent('Die Messwerte konnten nicht geladen werden.')
  })

  it('asks for no measurements where there is no body part', async () => {
    const { api, asked } = install(() => [LIVER])
    renderApp('/body?area=unassigned')
    expect(await screen.findByRole('heading', { name: 'Ohne Körperzuordnung' })).toBeVisible()
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/timeline' && call.query.get('body_area') === 'unassigned')).toBe(true))
    expect(asked()).toEqual([])
  })

  it('draws the history to scale: in time, between the smallest and the largest value of the series', () => {
    const points = sparkPoints([
      { at: '2026-01-01T12:00:00Z', value: 10 },
      { at: '2026-01-02T12:00:00Z', value: 30 },
      { at: '2026-01-05T12:00:00Z', value: 20 },
    ])
    // 56 × 18 with 2.5 of room around: the first value at the left and at the bottom, the largest at the top.
    expect(points[0]).toEqual([2.5, 15.5])
    expect(points[1]).toEqual([15.3, 2.5])
    expect(points[2]).toEqual([53.5, 9])
    // Equal values are a level line, not a line along the bottom.
    expect(sparkPoints([{ at: '2026-01-01T12:00:00Z', value: 5 }, { at: '2026-01-03T12:00:00Z', value: 5 }]).map(([, y]) => y)).toEqual([9, 9])
  })
})
