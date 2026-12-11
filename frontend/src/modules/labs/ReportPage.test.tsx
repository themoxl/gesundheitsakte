import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { ReportScope } from './ReportPage'

const scope: ReportScope = {
  total: 250, included: 240, omitted: 10, parameters: 27, includedParameters: 27,
  dates: 8, includedDates: 8, from: '2025-01-03', to: '2026-03-10',
}
const status = (ai: 'lokal' | 'cloud' | 'gesperrt') => ({ enabled: true, ai, provider: 'Testmodell', model: 'test', localOnly: { global: ai !== 'cloud', person: false } })
const source = { id: 'Q2', kind: 'observation', ref: { type: 'observation', id: 'synthetic-hb', label: 'Synthetische Messung', url: '/labs/hb?observation=synthetic-hb' }, locator: null, excerpt: null }
const preview = {
  id: 'pv-report', sha256: 'a'.repeat(64), expiresAt: '2026-12-03T10:10:00Z', purpose: 'thea.ask', personId: 'p1',
  provider: { id: 'x', name: 'Synthetischer Provider', kind: 'openai', model: 'demo', isLocal: false, host: 'example.com' },
  method: 'POST', url: 'https://example.com/chat', task: 'chat', bytes: 1200, system: 'Nur Test.',
  messages: [{ role: 'user', text: 'Synthetischer Laborbericht' }], images: [], schema: null, payloadText: '{}', requiresConfirmation: true,
}
function sse(events: Array<[string, unknown]>) {
  return new Response(events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(''), { headers: { 'Content-Type': 'text/event-stream' } })
}
function answer(threadId: string, text: string) {
  return sse([['status', { runId: 'run-report', threadId, text: 'Synthetische Verarbeitung' }], ['delta', { text }], ['sources', [source]], ['warning', { text: 'Bitte Quelle prüfen.' }], ['done', { status: 'done', threadId }]])
}

describe('laboratory report', () => {
  it('creates a comprehensive report for the requested period, retains source links and asks follow-up in the same report thread', async () => {
    let turns = 0
    const api = installFakeApi({
      'GET /api/v1/thea/status': () => status('lokal'),
      'GET /api/v1/labs/report/scope': () => scope,
      'POST /api/v1/thea/ask': () => answer('report-thread', ++turns === 1 ? '## Übersicht\n\nSynthetischer Verlauf [Q2].' : 'Synthetische Nachfrageantwort.'),
      'POST /api/v1/notes': ({ body }) => ({ id: 'saved-report', ...body as object }),
    })
    renderApp('/labs?tab=report&from=2025-01-01&to=2026-03-31')
    const generate = await screen.findByRole('button', { name: 'Bericht erstellen' }, { timeout: 10000 })
    await waitFor(() => expect(generate).toBeEnabled())
    expect(await screen.findByText(/10 weitere bestätigte Messungen/)).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/thea/ask')).toBe(false)
    expect(screen.queryByRole('combobox', { name: 'Parameter' })).not.toBeInTheDocument()
    fireEvent.click(generate)
    expect(await screen.findByText('Synthetischer Verlauf [Q2].')).toBeInTheDocument()
    const post = () => api.calls.filter((c) => c.path === '/api/v1/thea/ask')
    expect(post()[0]?.body).toMatchObject({ threadId: null, previewId: null, context: { module: 'labs', screen: 'report', personId: 'p1', entities: [], range: { from: '2025-01-01', to: '2026-03-31' } } })
    expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/thea/threads')).toBe(false)
    expect(screen.getByText('Bitte Quelle prüfen.')).toBeInTheDocument()
    fireEvent.click(screen.getByText('1 verwendete Quelle'))
    expect(screen.getByRole('link', { name: /Synthetische Messung/ })).toHaveAttribute('target', '_blank')

    fireEvent.change(screen.getByLabelText('Von'), { target: { value: '2026-01-01' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Deine Frage' }), { target: { value: 'Welche Verläufe sind dokumentiert?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Frage stellen' }))
    expect(await screen.findByText('Synthetische Nachfrageantwort.')).toBeInTheDocument()
    expect(post()[1]?.body).toMatchObject({ threadId: 'report-thread', context: { module: 'labs', screen: 'report', range: { from: '2025-01-01', to: '2026-03-31' } } })

    await waitFor(() => expect(screen.getByRole('button', { name: 'Als Notiz speichern' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Als Notiz speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/notes')).toBe(true))
    const note = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/notes')?.body
    expect(note).toMatchObject({ targetType: 'person', targetId: 'p1', tags: ['Laborbericht'] })
    expect((note as { text: string }).text).toContain('/labs/hb?observation=synthetic-hb')
    expect((note as { text: string }).text).toContain('Synthetische Nachfrageantwort.')
  }, 30000)

  it('never sends a cloud report until the exact preview is confirmed and sends nothing when it is cancelled', async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/report/scope': () => scope,
      'GET /api/v1/thea/status': () => status('cloud'),
      'POST /api/v1/thea/ask/preview': () => ({ preview, threadId: 'cloud-report' }),
      'POST /api/v1/thea/ask': () => answer('cloud-report', 'Synthetischer Cloudbericht.'),
    })
    renderApp('/labs?tab=report')
    const generate = await screen.findByRole('button', { name: 'Bericht erstellen' }, { timeout: 10000 })
    await waitFor(() => expect(generate).toBeEnabled())
    fireEvent.click(generate)
    const dialog = (await screen.findByTestId('egress-preview')).closest('dialog')!
    expect(api.calls.filter((c) => c.path === '/api/v1/thea/ask')).toHaveLength(0)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Abbrechen' }))
    await waitFor(() => expect(generate).toBeEnabled())
    expect(api.calls.filter((c) => c.path === '/api/v1/thea/ask')).toHaveLength(0)
    fireEvent.click(generate)
    const again = (await screen.findByTestId('egress-preview')).closest('dialog')!
    fireEvent.click(within(again).getByRole('button', { name: 'Senden' }))
    expect(await screen.findByText('Synthetischer Cloudbericht.')).toBeInTheDocument()
    expect(api.calls.find((c) => c.path === '/api/v1/thea/ask')?.body).toMatchObject({ threadId: 'cloud-report', previewId: 'pv-report', previewSha256: preview.sha256 })
  }, 30000)

  it('shows no confirmed values and cannot generate if the data or AI is unavailable', async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/report/scope': () => ({ ...scope, total: 0, included: 0, omitted: 0, parameters: 0, includedParameters: 0, dates: 0, includedDates: 0, from: null, to: null }),
      'GET /api/v1/thea/status': () => status('gesperrt'),
    })
    renderApp('/labs?tab=report')
    expect(await screen.findByText('Keine bestätigten Laborwerte im Zeitraum')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Bericht erstellen' })).toBeDisabled()
    expect(api.calls.some((c) => c.path === '/api/v1/thea/ask')).toBe(false)
  }, 30000)

  it('reopens explicitly saved person reports without entering or overwriting individual notes', async () => {
    const api = installFakeApi({
      'GET /api/v1/labs/report/scope': () => scope,
      'GET /api/v1/notes': ({ query }) => {
        expect(query.get('person_id')).toBe('p1')
        expect(query.get('target_type')).toBe('person')
        expect(query.get('tag')).toBe('Laborbericht')
        return { items: [{ id: 'report-note', text: 'Synthetischer gespeicherter Bericht.', createdAt: '2026-03-10T12:15:00Z' }], total: 1 }
      },
    })
    renderApp('/labs?tab=report')
    fireEvent.click(await screen.findByRole('button', { name: 'Gespeicherte Berichte' }, { timeout: 10000 }))
    fireEvent.click(await screen.findByText(/Laborbericht vom /))
    expect(await screen.findByText('Synthetischer gespeicherter Bericht.')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Notiz öffnen' })).toHaveAttribute('href', '/notes?note=report-note')
    expect(screen.queryByRole('combobox', { name: 'Parameter' })).not.toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.method !== 'GET')).toBe(false)
  }, 30000)
})
