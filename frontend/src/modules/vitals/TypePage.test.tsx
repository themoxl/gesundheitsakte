import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { chartTheme } from '@/core/charts'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { buildChartOption } from './VitalsChart'
import { fakeMeasurement, fakeOverview, fakeSeries } from './testFixtures'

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
      const last = api.calls.filter((c) => c.path === '/api/v1/vitals/series').at(-1)
      expect(last?.query.get('bucket')).toBe('week')
      expect(last?.query.get('date_from')).toBeNull()
      expect(last?.query.get('type')).toBe('weight')
    })
    expect(screen.getByText('72,4')).toBeInTheDocument()
  })

  it('builds the blood pressure chart with design colours and a labelled pulse panel', () => {
    const theme = { ...chartTheme(), series: ['c1', 'c2', 'c3', 'c4', 'c5', 'c6'], axis: 'ax', grid: 'gr' }
    const option = buildChartOption({ type: 'bp', bucket: 'raw', main: { label: 'Demo', series: fakeSeries('bp') }, selectedId: 'g1' }, theme, t)
    const series = option.series as Array<{ lineStyle: { color: string }; smooth: boolean; yAxisIndex: number; xAxisIndex: number }>
    expect(series.map((s) => s.lineStyle.color)).toEqual(['c1', 'c2', 'c3'])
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
