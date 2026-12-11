import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { chartTheme } from '@/core/charts'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { buildChartOption } from './VitalsChart'
import { fakeMeasurement, fakeOverview, fakeSeries } from './testFixtures'
import { journalWindow } from './journal'

const t = ((key: string) => key) as never

describe('vitals type page', { timeout: 30000 }, () => {
  it('shows chart, table and details; selecting a row fills Details and publishes the Thea context', async () => {
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'GET /api/v1/vitals/series': () => fakeSeries('bp'),
      'GET /api/v1/vitals/measurements': () => ({
        items: [fakeMeasurement(), fakeMeasurement({ id: 'g2', at: '2026-11-29T18:00:00Z', values: { systolic: 122, diastolic: 79, pulse: null }, note: null, source: 'csv', importId: 'i1' })],
        total: 2,
      }),
      'GET /api/v1/vitals/imports/i1': () => ({ id: 'i1', filename: 'tagebuch.xlsx' }),
    })
    renderApp('/vitals/bp')
    expect(await screen.findByRole('heading', { name: 'Blutdruck', level: 1 }, { timeout: 10000 })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: 'Verlauf Blutdruck' })).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Messungen' })
    expect(within(table).getByText('128')).toBeInTheDocument()
    expect(within(table).getByText('Tabellen-Import')).toBeInTheDocument()
    expect(screen.getByText('2 Einträge')).toBeInTheDocument()
    // no own thresholds or classifications anywhere on the page
    expect(document.body.textContent).not.toMatch(/Hypertonie|Grad 1|zu hoch|normal/i)

    await userEvent.click(screen.getByRole('button', { name: 'Was bedeutet das?' }))
    expect(await screen.findByText('Blutdruck verstehen')).toBeInTheDocument()
    expect(screen.getByText('Systolisch (SYS)')).toBeVisible()
    expect(screen.getByText(/keine Messung und kein Referenzbereich/)).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Erklärung' })).toHaveAttribute('aria-selected', 'true')

    await userEvent.click(within(table).getByText('128'))
    expect(await screen.findByText('128 mmHg')).toBeInTheDocument()
    expect(screen.getByText('nach dem Aufstehen', { selector: 'dd' })).toBeInTheDocument()
    await waitFor(() => {
      const ctx = api.calls
        .filter((c) => c.path === '/api/v1/thea/statements')
        .map((c) => c.body as { module: string; screen: string; selection: { type: string; id: string } | null; entities: Array<{ id: string }> })
        .find((b) => b.module === 'vitals' && b.selection?.id === 'g1')
      expect(ctx?.screen).toBe('trend')
      expect(ctx?.entities[0].id).toBe('bp_systolic')
    }, { timeout: 10000 })

    await userEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByText('Von Hand erfasst', { selector: 'dd' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'vital_measurement')).toBe(true))
  })

  it('switches aggregation and range and requests the series accordingly', async () => {
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'GET /api/v1/vitals/series': () => fakeSeries('weight'),
      'GET /api/v1/vitals/measurements': () => ({ items: [fakeMeasurement({ id: 'w1', type: 'weight', values: { value: 72.4 } })], total: 1 }),
    })
    renderApp('/vitals/weight')
    expect(await screen.findByRole('heading', { name: 'Gewicht', level: 1 }, { timeout: 10000 })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Woche' }))
    await userEvent.click(screen.getByRole('button', { name: 'Alle' }))
    await waitFor(() => {
      const last = api.calls.filter((c) => c.path === '/api/v1/vitals/series' && c.query.get('bucket') === 'week').at(-1)
      expect(last?.query.get('bucket')).toBe('week')
      expect(last?.query.get('date_from')).toBeNull()
      expect(last?.query.get('type')).toBe('weight')
    })
    expect(within(screen.getByRole('table', { name: 'Messungen' })).getByText('72,4')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Diagrammzeitraum' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Gesamte Historie' }))
    await waitFor(() => expect(api.calls.filter((c) => c.path === '/api/v1/vitals/measurements').at(-1)?.query.get('date_to')).toBeNull())
  })

  it('uses the historical day range and shows actual confirmed counts, weighted means and missing days', async () => {
    const series = fakeSeries('pulse')
    series.components[0].points = [
      { t: '2026-11-25T12:00:00Z', v: 60, min: 55, max: 65, n: 1, id: null },
      { t: '2026-11-28T12:00:00Z', v: 80, min: 70, max: 90, n: 3, id: null },
    ]
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'GET /api/v1/vitals/series': () => ({ ...series, bucket: 'day' }),
      'GET /api/v1/vitals/measurements': () => ({ items: [], total: 0 }),
    })
    renderApp('/vitals/pulse?date=2026-11-30&range=7')
    expect(await screen.findByText('Auswertung des Zeitraums')).toBeInTheDocument()
    expect(screen.getByText('75,0')).toBeInTheDocument()
    expect(screen.getByText('5 Tage ohne Messung')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '2 von 7 Tagen mit bestätigten Messungen' })).toBeInTheDocument()
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/vitals/series' && c.query.get('date_from') === '2026-11-24' && c.query.get('date_to') === '2026-11-30')).toBe(true))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/vitals/measurements' && c.query.get('date_from') === '2026-11-24' && c.query.get('date_to') === '2026-11-30')).toBe(true))
  })

  it('shows only this person’s overlapping journal events, opens event links and pre-fills exact measurement and manual ranges', async () => {
    const event = { id: 'ev-sport', personId: 'p1', kind: 'sport', title: 'Synthetische Aktivität', startAt: '2026-11-30T06:00:00Z', endAt: '2026-11-30T07:00:00Z', source: 'manual' }
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'GET /api/v1/vitals/series': () => fakeSeries('bp'),
      'GET /api/v1/vitals/measurements': () => ({ items: [fakeMeasurement()], total: 1 }),
      'GET /api/v1/journal/events': () => ({ items: [event, { ...event, id: 'other-person', personId: 'p2', title: 'Nicht meine Aktivität' }, { ...event, id: 'too-old', startAt: '2025-01-01T10:00:00Z', endAt: '2025-01-01T11:00:00Z', title: 'Alte Aktivität' }], total: 1 }),
    })
    renderApp('/vitals/bp?date=2026-11-30&range=7')
    const list = await screen.findByRole('region', { name: 'Dokumentierte Ereignisse im Zeitraum' })
    const eventLink = await within(list).findByRole('link', { name: /Synthetische Aktivität/ })
    expect(eventLink).toHaveAttribute('href', '/journal?event=ev-sport')
    expect(within(list).queryByText('Nicht meine Aktivität')).not.toBeInTheDocument()
    expect(within(list).queryByText('Alte Aktivität')).not.toBeInTheDocument()
    const query = api.calls.find((call) => call.path === '/api/v1/journal/events')?.query
    expect(query?.get('person_id')).toBe('p1')
    expect(query?.get('start')).toBe(journalWindow('2026-11-24', '2026-11-30').start)
    expect(query?.get('end')).toBe(journalWindow('2026-11-24', '2026-11-30').end)
    // Hide the chart marks without losing accessible links.
    await userEvent.click(screen.getByLabelText('Journal-Ereignisse in der Kurve'))
    expect(within(list).getByRole('link', { name: /Synthetische Aktivität/ })).toBeVisible()
    const table = await screen.findByRole('table', { name: 'Messungen' })
    await userEvent.click(within(table).getByText('128'))
    const pointLink = await screen.findByRole('link', { name: 'Ereignis zu diesem Zeitpunkt' })
    const pointParams = new URL(pointLink.getAttribute('href')!, 'https://app.test').searchParams
    expect(pointParams.get('start')).toBe(fakeMeasurement().at)
    expect(pointParams.has('end')).toBe(false)
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/thea/statements' && (c.body as { module?: string; entities?: Array<{ id: string }> }).module === 'vitals' && (c.body as { entities?: Array<{ id: string }> }).entities?.some((ref) => ref.id === event.id))).toBe(true))
    await userEvent.click(screen.getByRole('button', { name: 'Zeitabschnitt markieren' }))
    fireEvent.change(screen.getByLabelText('Beginn (Datum und Zeit)'), { target: { value: '2026-11-30T09:10' } })
    fireEvent.change(screen.getByLabelText('Ende (optional)'), { target: { value: '2026-11-30T09:00' } })
    expect(screen.getByRole('button', { name: 'Ereignis im Journal erfassen' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Ende (optional)'), { target: { value: '2026-11-30T10:20' } })
    const rangeLink = screen.getByRole('link', { name: 'Ereignis im Journal erfassen' })
    const rangeParams = new URL(rangeLink.getAttribute('href')!, 'https://app.test').searchParams
    expect(rangeParams.get('start')).toBe(new Date('2026-11-30T09:10').toISOString())
    expect(rangeParams.get('end')).toBe(new Date('2026-11-30T10:20').toISOString())
  })

  it('builds the blood pressure chart with design colours and a labelled pulse panel', () => {
    const theme = { ...chartTheme(), series: ['c1', 'c2', 'c3', 'c4', 'c5', 'c6'], axis: 'ax', grid: 'gr' }
    const option = buildChartOption({ type: 'bp', bucket: 'raw', main: { label: 'Demo', series: fakeSeries('bp') }, selectedId: 'g1' }, theme, t)
    const series = option.series as Array<{ lineStyle: { color: string; type: string }; smooth: boolean; yAxisIndex: number; xAxisIndex: number }>
    expect(series.map((s) => s.lineStyle.color)).toEqual(['c1', 'c2', 'c3'])
    expect(series.map((s) => s.lineStyle.type)).toEqual(['solid', 'dashed', 'dotted'])
    expect(series.every((s) => s.smooth === false)).toBe(true)
    expect(series[2].yAxisIndex).toBe(1)
    expect(series[2].xAxisIndex).toBe(1) // pulse in its own panel on the same time axis
    const xAxes = option.xAxis as Array<{ type: string; min: number; max: number }>
    expect(xAxes.map((x) => x.type)).toEqual(['time', 'time'])
    expect(xAxes[0].min).toBe(xAxes[1].min)
    const yAxes = option.yAxis as Array<{ name: string }>
    expect(yAxes).toHaveLength(2)
    expect(yAxes[1].name).toContain('/min')
  })
})
