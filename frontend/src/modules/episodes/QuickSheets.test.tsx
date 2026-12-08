import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { fakeCatalog, fakeEpisode } from './testFixtures'

async function openTile(name: RegExp) {
  renderApp('/capture/quick')
  const tile = await screen.findByRole('button', { name }, { timeout: 10000 })
  await userEvent.click(tile)
  return screen.findByRole('dialog')
}

describe('episodes quick capture', () => {
  it('records a temperature for the running episode', async () => {
    const api = installFakeApi({
      'GET /api/v1/episodes/active': () => fakeEpisode(),
      'POST /api/v1/episodes/e1/temperatures': (call) => ({ id: 'o9', unit: 'Cel', linked: true, ...(call.body as object) }),
    })
    const sheet = await openTile(/Fieber messen/)
    expect(await within(sheet).findByText(/Episode „Fieber“ läuft seit/)).toBeInTheDocument()
    await userEvent.type(within(sheet).getByLabelText('Temperatur (°C)'), '38,6')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/episodes/e1/temperatures')).toBeTruthy())
    const body = api.calls.find((c) => c.path === '/api/v1/episodes/e1/temperatures')?.body as { value: number; at: string }
    expect(body.value).toBe(38.6)
    expect(body.at).toMatch(/Z$/)
  })

  it('starts an episode when none is running', async () => {
    const api = installFakeApi({
      'GET /api/v1/episodes/active': () => null,
      'POST /api/v1/episodes': (call) => fakeEpisode({ id: 'e7', title: (call.body as { title: string }).title }),
      'POST /api/v1/episodes/e7/temperatures': () => ({ id: 'o1', value: 39, unit: 'Cel', at: new Date().toISOString(), site: null, note: null, source: 'manual', linked: true }),
    })
    const sheet = await openTile(/Fieber messen/)
    expect(await within(sheet).findByText('Keine laufende Episode.')).toBeInTheDocument()
    await userEvent.type(within(sheet).getByLabelText('Temperatur (°C)'), '39')
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.path === '/api/v1/episodes/e7/temperatures')).toBeTruthy())
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/episodes')?.body).toMatchObject({ personId: 'p1', title: 'Fieber' })
  })

  it('logs an administration exactly as entered, without dose suggestions', async () => {
    const api = installFakeApi({
      'GET /api/v1/episodes/active': () => fakeEpisode(),
      'GET /api/v1/episodes/administrations': () => ({ items: [], total: 0 }),
      'POST /api/v1/episodes/administrations': (call) => ({ id: 'a5', ...(call.body as object) }),
    })
    const sheet = await openTile(/Gabe notieren/)
    await userEvent.type(within(sheet).getByLabelText('Mittel'), 'Fiebersaft')
    await userEvent.type(within(sheet).getByLabelText('Menge (wie notiert)'), '1 Messlöffel')
    expect(within(sheet).getByText(/keine Dosier- oder Zeitempfehlungen/)).toBeInTheDocument()
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/episodes/administrations')).toBeTruthy())
    expect(api.calls.find((c) => c.path === '/api/v1/episodes/administrations' && c.method === 'POST')?.body).toMatchObject({
      personId: 'p1',
      episodeId: 'e1',
      medicationLabel: 'Fiebersaft',
      doseText: '1 Messlöffel',
    })
  })

  it('records a symptom with intensity', async () => {
    const api = installFakeApi({
      'GET /api/v1/episodes/active': () => fakeEpisode(),
      'GET /api/v1/episodes/symptom-catalog': () => fakeCatalog,
      'POST /api/v1/episodes/symptoms': (call) => ({ id: 's5', ...(call.body as object) }),
    })
    const sheet = await openTile(/^Symptom/)
    await userEvent.click(await within(sheet).findByRole('button', { name: 'Husten' }))
    await userEvent.click(within(sheet).getByRole('button', { name: '2' }))
    await userEvent.click(within(sheet).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/episodes/symptoms')).toBeTruthy())
    expect(api.calls.find((c) => c.path === '/api/v1/episodes/symptoms')?.body).toMatchObject({ symptom: 'cough', intensity: 2, episodeId: 'e1' })
  })
})
