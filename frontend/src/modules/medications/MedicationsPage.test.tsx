import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { todayIso } from '@/core/format'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { asNeeded, detail, medication, paused, plan } from './fixtures'
import medicationsModule from './index'

const T = { timeout: 10000 }

function fakeBackend(extra: Parameters<typeof installFakeApi>[0] = {}) {
  return installFakeApi({
    'GET /api/v1/medications/medications': () => ({ items: [medication, asNeeded, paused], total: 3 }),
    'GET /api/v1/medications/medications/m1': () => detail,
    'GET /api/v1/pharmacy/medications/m1/inventory': () => ({ medicationId: 'm1', personId: 'p1', name: medication.name, items: [], receipts: [] }),
    'GET /api/v1/medications/atc-status': () => ({ count: 0, sourceVersion: null }),
    'GET /api/v1/providers': () => ({ items: [], total: 0 }),
    'GET /api/v1/notes': () => ({ items: [], total: 0 }),
    ...extra,
  })
}

describe('medications module', () => {
  it('declares nav, routes, reviewers, quick capture and widget', () => {
    expect(medicationsModule.id).toBe('medications')
    expect(medicationsModule.nav?.[0]).toMatchObject({ to: '/medications', icon: 'pill', group: 'medication', order: 10 })
    expect(medicationsModule.routes?.map((r) => r.path)).toEqual(['medications', 'medications/plan', 'medications/scan'])
    expect(medicationsModule.captureReviewers?.map((r) => r.kind)).toEqual(['medications.bmp', 'medications.plan_photo'])
    expect(medicationsModule.quickCapture?.[0].to).toBe('/medications/scan')
    expect(medicationsModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('lists active medications with schedule and reach and publishes the Thea context', async () => {
    const api = fakeBackend()
    renderApp('/medications')
    const table = await screen.findByRole('table', { name: 'Medikamente' }, T)
    expect(within(table).getByText('Testpril Beispiel')).toBeInTheDocument()
    expect(within(table).getByText('1-0-1-0 Stück')).toBeInTheDocument()
    const scheme = within(table).getByRole('group', { name: 'Schema' })
    expect(within(scheme).getByText('morgens')).toBeInTheDocument()
    expect(within(scheme).getByText('mittags')).toBeInTheDocument()
    expect(within(scheme).getByText('abends')).toBeInTheDocument()
    expect(within(scheme).getByText('zur Nacht')).toBeInTheDocument()
    expect(scheme.querySelectorAll('[data-dose="true"]')).toHaveLength(2)
    expect(within(table).getByText('bis 16.12.2026')).toBeInTheDocument()
    expect(within(table).getByText('bei Bedarf')).toBeInTheDocument()
    expect(within(table).queryByText('Pausiert Beispiel')).toBeNull() // filter "Aktiv" by default
    fireEvent.click(screen.getByRole('button', { name: /Alle/ }))
    expect(within(table).getByText('Pausiert Beispiel')).toBeInTheDocument()
    await waitFor(
      () =>
        expect(
          api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'medications'),
        ).toBeTruthy(),
      { timeout: 10000 },
    )
  })

  it('shows inventory, pickup history and schedule history when a row is selected', async () => {
    fakeBackend({
      'GET /api/v1/pharmacy/medications/m1/inventory': () => ({
        medicationId: 'm1',
        personId: 'p1',
        name: medication.name,
        items: [
          { id: 'expired', name: medication.name, expiryState: 'expired', effectiveExpiry: '2025-03-31', expirySource: 'printed', expiryPrecision: 'month', quantity: 50, remaining: 5, unit: 'Tabletten' },
          { id: 'previous', name: medication.name, expiryState: 'soon', effectiveExpiry: '2027-03-31', expirySource: 'printed', expiryPrecision: 'month', quantity: 50, remaining: 30, unit: 'Tabletten' },
          { id: 'latest', name: medication.name, expiryState: 'ok', effectiveExpiry: '2027-08-31', expirySource: 'printed', expiryPrecision: 'month', quantity: 50, remaining: null, unit: 'Tabletten' },
          { id: 'unknown', name: medication.name, expiryState: 'unknown', effectiveExpiry: null, expirySource: null, expiryPrecision: null, quantity: null, remaining: null, unit: 'Tabletten' },
        ],
        receipts: [{ id: 'r1', receivedOn: todayIso(), packageCount: 2 }],
      }),
    })
    renderApp('/medications?medication=m1')
    expect(await screen.findByText('Verlauf des Schemas', {}, T)).toBeInTheDocument()
    expect(screen.getByText('1/2-0-1/2-0 Stück')).toBeInTheDocument()
    expect(screen.getByText(/Rezept holen bis 09.12.2026/)).toBeInTheDocument()
    expect(screen.getByText(/keine Empfehlung/)).toBeInTheDocument()
    const stock = within(await screen.findByRole('region', { name: 'Bestand' }, T))
    expect(await stock.findByText('4 Packungen', {}, T)).toBeInTheDocument()
    expect(stock.getByText('80 Tabletten')).toBeInTheDocument()
    expect(stock.getByText('Nächster Verfall 03/2027')).toBeInTheDocument()
    expect(stock.getByText('Heute 2 Packungen erhalten')).toBeInTheDocument()
    expect(stock.getByText('Menge offen')).toBeInTheDocument()
    expect(stock.getByRole('link', { name: /Packung 2/ })).toHaveAttribute('href', '/pharmacy?item=previous')
    expect(stock.getByRole('link', { name: 'Packungen erhalten' })).toHaveAttribute('href', '/pharmacy/scan?medication=m1')
  })

  it('creates a medication with its schedule as prescribed', async () => {
    const api = fakeBackend({
      'POST /api/v1/medications/medications': (call) => ({ ...detail, ...(call.body as object), id: 'm9' }),
    })
    renderApp('/medications?new=1')
    const form = await screen.findByRole('form', { name: 'Medikament erfassen' }, T)
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Neumittel Beispiel' } })
    fireEvent.change(within(form).getByLabelText('morgens'), { target: { value: '1/2' } })
    fireEvent.change(within(form).getByLabelText('abends'), { target: { value: '1' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/medications/medications')).toBeTruthy(), T)
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/medications/medications')!.body as Record<string, unknown>
    expect(body).toMatchObject({ personId: 'p1', name: 'Neumittel Beispiel', status: 'active' })
    expect(body.schedule).toMatchObject({ kind: 'structured', morning: '1/2', midday: '0', evening: '1', night: '0', unit: 'Stück' })
  })

  it('renders the printable plan in BMP-like layout', async () => {
    const api = fakeBackend({ 'GET /api/v1/medications/plan': () => plan })
    renderApp('/medications/plan')
    expect(await screen.findByText('Medikationsplan für Demo Kind', {}, T)).toBeInTheDocument()
    expect(screen.getByText('Dauermedikation')).toBeInTheDocument()
    expect(screen.getByText('Bedarfsmedikation')).toBeInTheDocument()
    expect(screen.getByText('max. 3x täglich')).toBeInTheDocument()
    expect(screen.getByText('morgens')).toBeInTheDocument()
    expect(screen.getByText('zur Nacht')).toBeInTheDocument()
    expect(screen.getByText(/kein bundeseinheitlicher Medikationsplan/)).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/medications/plan' && c.query.get('person_id') === 'p1')).toBe(true)
  })
})
