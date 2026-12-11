import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import vitalsModule from './index'
import { fakeMeasurement, fakeOverview } from './testFixtures'

async function openTile(name: RegExp) {
  renderApp('/capture/quick')
  const tile = await screen.findByRole('button', { name }, { timeout: 10000 })
  await userEvent.click(tile)
  return screen.findByRole('dialog')
}

describe('vitals quick capture', { timeout: 30000 }, () => {
  it('declares the quick capture tiles, routes, widget and settings panel', () => {
    expect(vitalsModule.quickCapture?.map((tile) => tile.id)).toEqual(['vitals-bp', 'vitals-weight', 'vitals-temperature', 'vitals-spo2', 'vitals-pulse'])
    expect(vitalsModule.routes?.map((r) => r.path)).toEqual(['vitals', 'vitals/import', 'vitals/integrations', 'vitals/:type'])
    expect(vitalsModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
    expect(vitalsModule.settingsPanels?.[0].id).toBe('vitals-integrations')
  })

  it('saves a blood pressure panel with pulse in two taps (time = now)', async () => {
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'POST /api/v1/vitals/measurements': (call) => fakeMeasurement({ values: (call.body as { values: Record<string, number> }).values }),
    })
    const sheet = await openTile(/^Blutdruck/)
    expect(within(sheet).getByText('Demo Kind')).toBeInTheDocument()
    expect(await within(sheet).findByText(/Zuletzt: 128\/82 mmHg/)).toBeInTheDocument()
    await userEvent.type(within(sheet).getByLabelText('Systolisch'), '131')
    await userEvent.type(within(sheet).getByLabelText('Diastolisch'), '84')
    await userEvent.type(within(sheet).getByLabelText('Puls (1/min, optional)'), '66')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/vitals/measurements')).toBeTruthy())
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/vitals/measurements')?.body as {
      personId: string
      type: string
      at: string
      values: Record<string, number>
    }
    expect(body).toMatchObject({ personId: 'p1', type: 'bp', values: { systolic: 131, diastolic: 84, pulse: 66 } })
    expect(body.at).toMatch(/Z$/)
    expect(Math.abs(Date.now() - new Date(body.at).getTime())).toBeLessThan(60_000)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('records a weight with decimal comma at a custom time and shows backend errors', async () => {
    let attempts = 0
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => fakeOverview(),
      'POST /api/v1/vitals/measurements': () => {
        attempts += 1
        if (attempts === 1) {
          return new Response(JSON.stringify({ detail: { code: 'implausible_value', message: 'x', component: 'value' } }), { status: 400 })
        }
        return fakeMeasurement({ id: 'w1', type: 'weight', values: { value: 72.4 } })
      },
    })
    const sheet = await openTile(/^Gewicht/)
    await userEvent.type(within(sheet).getByLabelText('Gewicht (kg)'), '72,4')
    await userEvent.type(within(sheet).getByLabelText('Notiz (optional)'), 'synthetische Notiz')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Andere Zeit' }))
    const time = within(sheet).getByLabelText('Zeitpunkt') as HTMLInputElement
    await userEvent.clear(time)
    await userEvent.type(time, '2026-11-29T07:15')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    expect(await within(sheet).findByRole('alert')).toHaveTextContent('außerhalb des plausiblen Bereichs')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(attempts).toBe(2))
    const body = api.calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/vitals/measurements')[1]?.body as { values: { value: number }; at: string; type: string; note: string }
    expect(body.type).toBe('weight')
    expect(body.values.value).toBe(72.4)
    expect(body.note).toBe('synthetische Notiz')
    expect(new Date(body.at).getDate()).toBe(29)
  })

  it('validates input before sending', async () => {
    const api = installFakeApi({ 'GET /api/v1/vitals/overview': () => fakeOverview() })
    const sheet = await openTile(/^Blutdruck/)
    await userEvent.type(within(sheet).getByLabelText('Systolisch'), '120')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    expect(within(sheet).getByRole('alert')).toHaveTextContent('systolischen und diastolischen')
    expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/vitals/measurements')).toBe(false)
  })
})
