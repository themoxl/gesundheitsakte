import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { comparablePoints, indexedSeries, matrixPoints, periodChange } from './components/compareModel'
import { catalog, cell, matrix } from './testData'
import type { LabMatrix, LabSeries, MatrixRow } from './api'

const glucose: MatrixRow = { ...matrix.rows[1], cells: [
  cell('2025-09-01', 80, { observationId: 'glucose0', unit: 'mg/dL', refLow: 70, refHigh: 99 }),
  cell('2026-03-12', 100, { observationId: 'glucose1', unit: 'mg/dL', refLow: 70, refHigh: 99, documentId: 'glucose-doc', pageNo: 1 }),
] }
const data: LabMatrix = { ...matrix, rows: [matrix.rows[0], glucose] }
function labSeries(row: MatrixRow): LabSeries {
  return { code: catalog.codes.find((code) => code.id === row.code)!, unit: row.unit, decimals: row.decimals,
    unitSystem: 'conventional', availableSystems: ['conventional'], unverifiedCount: 0,
    points: matrixPoints(row.cells).map((point) => ({ ...point, rawValue: null, rawUnit: null, rawReference: null })) }
}

describe('labor longitudinal comparison', () => {
  it('charts multiple measurements automatically, offers a normalized comparison, and opens source/notes for a real observation', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/matrix': () => data,
      'GET /api/v1/labs/series': (call) => labSeries(data.rows.find((row) => row.code === call.query.get('code'))!),
    })
    renderApp('/labs/compare')
    expect(await screen.findByRole('heading', { name: 'Laborverläufe & Vergleich' })).toBeVisible()
    expect(await screen.findByRole('img', { name: /Hämoglobin/ })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: /Glukose/ })).toBeInTheDocument()
    expect(screen.queryByLabelText('Datum A')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Gemeinsamer Index' }))
    expect(await screen.findByRole('img', { name: 'Gemeinsamer Indexverlauf' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Letzter Wert: Glukose/ }))
    fireEvent.click(await screen.findByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByRole('img', { name: 'Seite 1 des Quelldokuments' })).toHaveAttribute('src', '/api/v1/documents/glucose-doc/pages/1/image')
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/notes' && call.query.get('target_id') === 'glucose1')).toBe(true))
    const picker = screen.getByLabelText('Parametergruppe')
    fireEvent.change(picker, { target: { value: 'glukose' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sichtbare Parameter auswählen' }))
    expect(screen.queryByRole('img', { name: /Hämoglobin/ })).not.toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Glukose/ })).toBeInTheDocument()
  })

  it('filters time and links to a report with the same range', async () => {
    installFakeApi({ 'GET /api/v1/labs/matrix': () => data, 'GET /api/v1/labs/series': (call) => labSeries(data.rows.find((row) => row.code === call.query.get('code'))!) })
    renderApp('/labs/compare')
    await screen.findByRole('img', { name: /Glukose/ })
    fireEvent.click(screen.getByRole('button', { name: 'Eigener Zeitraum' }))
    fireEvent.change(screen.getByLabelText('Von'), { target: { value: '2026-01-01' } })
    fireEvent.change(screen.getByLabelText('Bis'), { target: { value: '2026-07-01' } })
    expect(screen.queryByRole('button', { name: /Erster Wert: Glukose.*2025/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Erster Wert: Glukose.*2026/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'KI-Bericht für diesen Zeitraum' })).toHaveAttribute('href', '/labs?tab=report&from=2026-01-01&to=2026-07-01')
    fireEvent.change(screen.getByLabelText('Bis'), { target: { value: '2024-01-01' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('Das Enddatum muss am oder nach dem Startdatum liegen.')
  })

  it('does not compute a delta or normalized trend from bounds or mixed units', () => {
    const points = matrixPoints([cell('2025-09-01', 5), cell('2026-03-12', 10, { comparator: '<' })])
    expect(comparablePoints(points, 'g/dL')).toHaveLength(1)
    expect(periodChange(points)).toBeNull()
    expect(indexedSeries([{ row: data.rows[0], unit: 'g/dL', decimals: 1, points }])).toEqual([])
    expect(periodChange(matrixPoints([cell('2025-09-01', 5), cell('2026-03-12', 6, { unit: 'mg/dL' })]))).toBeNull()
    expect(indexedSeries([{ row: data.rows[0], unit: 'g/dL', decimals: 1, points: matrixPoints(data.rows[0].cells) }])[0].indexed[0].value).toBe(100)
  })
})
