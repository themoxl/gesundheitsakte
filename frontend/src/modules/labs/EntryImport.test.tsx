import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { catalog, csvPreview } from './testData'

describe('labs entry and import', () => {
  it('manual entry posts the typed values', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/catalog': () => catalog,
      'POST /api/v1/labs/entries': () => ({ id: 'r1', values: [] }),
    })
    const { router } = renderApp('/labs/new')
    const select = await screen.findByRole('combobox', { name: 'Parameter Zeile 1' }, { timeout: 15000 })
    await screen.findAllByRole('option', { name: 'Hämoglobin' })
    fireEvent.change(select, { target: { value: 'hb' } })
    expect(screen.getByRole('textbox', { name: 'Einheit Zeile 1' })).toHaveValue('g/dL')
    fireEvent.change(screen.getByRole('textbox', { name: 'Wert Zeile 1' }), { target: { value: '13,4' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Referenz Zeile 1' }), { target: { value: '12 - 16' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Labor (optional)' }), { target: { value: 'Synthetisches Labor' } })
    fireEvent.click(screen.getByRole('button', { name: '1 Wert speichern' }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/labs/entries')
      expect(call?.body).toMatchObject({
        personId: 'p1',
        labName: 'Synthetisches Labor',
        items: [{ code: 'hb', value: '13,4', unit: 'g/dL', reference: '12 - 16' }],
      })
    })
    await waitFor(() => expect(router.state.location.pathname).toBe('/labs'))
  })

  it('csv import: preview, review and apply', { timeout: 30000 }, async () => {
    const capture = {
      id: 'c1', personId: 'p1', documentId: null, module: 'labs', kind: 'labs.lab_report', schemaVersion: 1,
      payload: csvPreview.payload, checks: csvPreview.checks, status: 'review', method: 'parser', model: null, error: null,
      appliedRefs: null, appliedAt: null, createdAt: '2026-03-12T10:00:00Z', updatedAt: '2026-03-12T10:00:00Z',
    }
    const api = installFakeApi({
      'GET /api/v1/labs/catalog': () => catalog,
      'POST /api/v1/labs/import/csv': (call) =>
        String(call.body).includes('capture') ? { captureId: 'c1', itemCount: 1, status: 'review' } : csvPreview,
      'GET /api/v1/capture/c1': () => capture,
      'PUT /api/v1/capture/c1/payload': (call) => ({ ...capture, payload: (call.body as { payload: unknown }).payload }),
      'POST /api/v1/capture/c1/apply': () => ({ ...capture, status: 'applied', appliedRefs: [{ type: 'lab_report', id: 'r1', label: '' }, { type: 'observation', id: 'o1', label: '' }] }),
    })
    const { container, router } = renderApp('/labs/import')
    await screen.findByRole('heading', { level: 1, name: 'CSV importieren' }, { timeout: 15000 })
    const input = container.querySelector('input[type="file"]') as HTMLInputElement
    const file = new File(['Parameter;Einheit;Normbereich;Wert_12.03.2026\nHämoglobin;g/dl;12,0 - 16,0;13,1\n'], 'synthetisch.csv', { type: 'text/csv' })
    fireEvent.change(input, { target: { files: [file] } })
    expect(await screen.findByText('Labor-CSV (Breitformat)', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText(/Nicht übernommen: Status, Empfehlung/)).toBeInTheDocument()
    const preview = api.calls.find((c) => c.path === '/api/v1/labs/import/csv')
    expect(String(preview?.body)).toContain('preview')

    fireEvent.click(screen.getByRole('button', { name: '1 Wert zur Prüfung übernehmen' }))
    const applyButton = await screen.findByRole('button', { name: 'Übernehmen' }, { timeout: 10000 })
    const confirm = screen.getByRole('checkbox', { name: 'Hämoglobin bestätigen' })
    expect(confirm).not.toBeDisabled()
    fireEvent.click(confirm)
    fireEvent.click(applyButton)
    await waitFor(() => {
      const put = api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/capture/c1/payload')
      expect((put?.body as { payload: { items: Array<{ confirmed: boolean }> } }).payload.items[0].confirmed).toBe(true)
      expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/capture/c1/apply')).toBe(true)
    })
    await waitFor(() => expect(router.state.location.pathname).toBe('/labs'))
  })

  it('dashboard widget shows the latest values neutrally', { timeout: 30000 }, async () => {
    installFakeApi({
      'GET /api/v1/labs/latest': () => ({
        date: '2026-03-12',
        unverifiedCount: 0,
        reportCount: 1,
        values: [
          { observationId: 'o1', code: 'hb', name: 'Hämoglobin', panel: 'blutbild', date: '2026-03-12', valueNum: 16.8, comparator: null, valueText: null, unit: 'g/dL', refLow: 12, refHigh: 16, refText: null, out: 'H' },
        ],
      }),
    })
    renderApp('/')
    expect(await screen.findByText('Letzte Laborwerte', {}, { timeout: 15000 })).toBeInTheDocument()
    expect(await screen.findByText('16,8 g/dL')).toBeInTheDocument()
    expect(screen.getByText('Abnahme vom 12.03.2026')).toBeInTheDocument()
  })
})
