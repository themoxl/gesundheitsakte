import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { catalog, series } from './testData'

describe('labs trend page', () => {
  it('renders the value table, switches the unit system and publishes the Thea context', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/catalog': () => catalog,
      'GET /api/v1/labs/series': (call) =>
        call.query.get('unit_system') === 'si'
          ? { ...series, unit: 'mmol/L', unitSystem: 'si', points: series.points.map((p) => ({ ...p, unit: 'mmol/L', valueNum: p.valueNum! / 18 })) }
          : series,
    })
    renderApp('/labs/glucose')
    expect(await screen.findByRole('heading', { level: 1, name: 'Glukose' }, { timeout: 15000 })).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Werte Glukose' })
    expect(within(table).getByText('01.02.2025')).toBeInTheDocument()
    expect(within(table).getByText('110')).toBeInTheDocument()
    expect(within(table).getByText('6,1 mmol/l')).toBeInTheDocument() // as printed
    expect(within(table).getByText('H', { selector: '.lab-flag' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'SI' }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/api/v1/labs/series' && c.query.get('unit_system') === 'si')).toBe(true),
    )
    expect(await screen.findByRole('columnheader', { name: 'Wert (mmol/L)' })).toBeInTheDocument()

    // click a row -> details in the right panel
    fireEvent.click(within(table).getByText('01.02.2024'))
    expect(await screen.findByText('Wie im Befund', {}, { timeout: 10000 })).toBeInTheDocument()

    await waitFor(
      () => {
        const call = api.calls.findLast(
          (c) => c.path === '/api/v1/thea/statements' && (c.body as { screen?: string }).screen === 'trend',
        )
        expect(call).toBeTruthy()
        // ids decide the Thea query; the label may still be the code when the context is published before the catalog
        expect((call!.body as { entities: unknown[] }).entities).toEqual([expect.objectContaining({ type: 'observation_code', id: 'glucose' })])
      },
      { timeout: 10000 },
    )
  })

  it('keeps the first confirmed measurement and its source accessible outside the date filter', async () => {
    installFakeApi({ 'GET /api/v1/labs/series': () => series })
    renderApp('/labs/glucose?observation=s2')
    const summary = await screen.findByRole('region', { name: 'Persönlicher Verlauf' })
    expect(within(summary).getByRole('button', { name: /Letzte Messung.*110 mg\/dL/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Notiz zum Messwert' })).toHaveAttribute('href', '/labs?tab=recommendations&observation=s2')
    fireEvent.click(screen.getByRole('button', { name: '1 J' }))
    fireEvent.click(within(summary).getByRole('button', { name: /Erste Messung.*01.02.2024.*90 mg\/dL/ }))
    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(screen.getByRole('img', { name: 'Seite 2 des Quelldokuments' })).toHaveAttribute('src', '/api/v1/documents/d1/pages/2/image')
  })

  it('compare page shows both dates and a neutral difference', { timeout: 30000 }, async () => {
    installFakeApi({
      'GET /api/v1/labs/compare': () => ({
        dates: ['2025-06-01', '2026-06-01'],
        dateA: '2025-06-01',
        dateB: '2026-06-01',
        unitSystem: 'conventional',
        rows: [
          {
            key: 'hb', kind: 'code', code: 'hb', name: 'Hämoglobin', panel: 'blutbild', unit: 'g/dL', decimals: 1, delta: 0.6,
            a: { date: '2025-06-01', observationId: 'a', valueNum: 13, comparator: null, valueText: null, unit: 'g/dL', refLow: null, refHigh: null, refText: null, labFlag: null, out: null, converted: false, count: 1, reportId: null, documentId: null, pageNo: null, labName: null, inputIds: [] },
            b: { date: '2026-06-01', observationId: 'b', valueNum: 13.6, comparator: null, valueText: null, unit: 'g/dL', refLow: null, refHigh: null, refText: null, labFlag: null, out: null, converted: false, count: 1, reportId: null, documentId: null, pageNo: null, labName: null, inputIds: [] },
          },
        ],
      }),
    })
    renderApp('/labs/compare')
    expect(await screen.findByRole('heading', { level: 1, name: 'Vergleich' }, { timeout: 15000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Zwei Zeitpunkte' }))
    expect(await screen.findByText('+0,6')).toBeInTheDocument()
    expect(screen.getByText('13,6')).toBeInTheDocument()
  })

  it('derived trend page shows formula and literature reference', { timeout: 30000 }, async () => {
    installFakeApi({
      'GET /api/v1/labs/catalog': () => catalog,
      'GET /api/v1/labs/derived/tg_hdl_ratio/series': () => ({
        marker: catalog.markers[0],
        points: [{ date: '2026-03-12', valueNum: 2.5, inputs: [{ input: 'hdl', code: 'hdl', observationId: 'x', valueNum: 60, unit: 'mg/dL' }] }],
      }),
    })
    renderApp('/labs/derived/tg_hdl_ratio')
    expect(await screen.findByRole('heading', { level: 1, name: 'TG/HDL-Quotient' }, { timeout: 15000 })).toBeInTheDocument()
    expect(await screen.findByText('triglycerides / hdl')).toBeInTheDocument()
    expect(screen.getByText('Testquelle 2003')).toBeInTheDocument()
    expect(screen.getByText('2,50')).toBeInTheDocument()
  })
})
