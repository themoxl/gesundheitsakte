/** AI summary in the notes tab: ready summary with quotes (page jump), local start, cloud preview, AI off. */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { quoteInText } from './DocumentSummary'
import { fakeDocument } from './testData'

const T = { timeout: 10000 }

const detail = {
  ...fakeDocument({ mime: 'image/png', pageCount: 2, kind: 'imaging_report', title: 'Synthetisches Knie-MRT', originalFilename: 'mrt.png' }),
  pages: [1, 2].map((pageNo) => ({ pageNo, width: 595, height: 842, textSource: 'ocr', hasText: true, imageUrl: `/api/v1/documents/d1/pages/${pageNo}/image` })),
}

const localAi = { available: true, requiresPreview: false, blocked: false, provider: 'LM Studio', model: 'synth-model', isLocal: true }

const readySummary = {
  state: 'ready',
  error: null,
  jobId: 'j1',
  summary: 'Synthetischer MRT-Befund des rechten Knies.',
  points: [{ text: 'Am Innenmeniskus wurde eine Signalanhebung gesehen.', page: 2, quote: 'Innenmeniskus mit Signalanhebung' }],
  warnings: [],
  provider: 'LM Studio',
  model: 'synth-model',
  isLocal: true,
  stale: false,
  createdAt: '2026-12-04T08:00:00Z',
  updatedAt: '2026-12-04T08:00:00Z',
}

async function openNotes(path = '/documents/d1') {
  renderApp(path)
  expect(await screen.findByRole('heading', { level: 1, name: 'Synthetisches Knie-MRT' }, T)).toBeInTheDocument()
  await userEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
  return screen.findByRole('region', { name: 'KI-Zusammenfassung' }, T)
}

describe('quoteInText', () => {
  it('detects a quote that the key point already repeats', () => {
    expect(quoteInText('In der Beurteilung steht: „Geringer Gelenkerguss.“', 'Geringer Gelenkerguss.')).toBe(true)
    expect(quoteInText('Am Innenmeniskus wurde eine Signalanhebung gesehen.', 'Innenmeniskus mit Signalanhebung')).toBe(false)
  })
})

describe('document AI summary', { timeout: 30000 }, () => {
  it('shows the summary with quotes; a quote jumps to its page', async () => {
    installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/summary': () => ({ summary: readySummary, ai: localAi, hasText: true }),
    })
    const card = await openNotes()
    expect(within(card).getByText('Synthetischer MRT-Befund des rechten Knies.')).toBeInTheDocument()
    expect(within(card).getByText('„Innenmeniskus mit Signalanhebung“')).toBeInTheDocument()
    expect(within(card).getByText(/Keine ärztliche Beurteilung/i)).toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: 'S. 2' }))
    await waitFor(() => expect(document.querySelector('.doc-thumb[aria-current="true"] span')?.textContent).toBe('Seite 2'), T)
    expect(within(card).getByRole('button', { name: 'Neu erstellen' })).toBeInTheDocument()
  })

  it('starts a local summary with one click and shows the running state', async () => {
    let started = false
    const api = installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/summary': () => ({
        summary: started ? { ...readySummary, state: 'running', summary: '', points: [] } : null,
        ai: localAi,
        hasText: true,
      }),
      'POST /api/v1/documents/d1/summary': () => {
        started = true
        return { ...readySummary, state: 'queued', summary: '', points: [] }
      },
    })
    const card = await openNotes()
    await userEvent.click(within(card).getByRole('button', { name: 'Zusammenfassen' }))
    expect(await within(card).findByText('Thea fasst zusammen …', undefined, T)).toBeInTheDocument()
    const post = api.calls.find((c: FakeCall) => c.method === 'POST' && c.path === '/api/v1/documents/d1/summary')
    expect(post?.body).toEqual({})
    expect(api.calls.some((c: FakeCall) => c.path.endsWith('/summary/preview'))).toBe(false)
  })

  it('asks for the egress preview with a cloud provider and sends its id', async () => {
    const api = installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/summary': () => ({
        summary: null,
        ai: { ...localAi, requiresPreview: true, isLocal: false, provider: 'Claude' },
        hasText: true,
      }),
      'POST /api/v1/documents/d1/summary/preview': () => ({
        preview: {
          id: 'prev1', sha256: 'c'.repeat(64), expiresAt: '2026-12-04T12:10:00Z', purpose: 'documents.summary', personId: 'p1',
          provider: { id: 'prov2', name: 'Claude', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
          method: 'POST', url: 'https://api.anthropic.com/v1/messages', task: 'extract', bytes: 2048, system: 'Synthetischer Systemtext',
          messages: [{ role: 'user', text: 'DOKUMENT: Synthetisches Knie-MRT' }], images: [], schema: null,
          payloadText: '{"model":"claude-sonnet-5-5"}', requiresConfirmation: true,
        },
      }),
      'POST /api/v1/documents/d1/summary': () => ({ ...readySummary, state: 'queued', summary: '', points: [] }),
    })
    const card = await openNotes()
    expect(within(card).getByText(/Vor dem Senden siehst du genau/)).toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: 'Zusammenfassen' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Senden' }, T))
    await waitFor(() => {
      const post = api.calls.find((c: FakeCall) => c.method === 'POST' && c.path === '/api/v1/documents/d1/summary')
      expect(post?.body).toEqual({ previewId: 'prev1', previewSha256: 'c'.repeat(64) })
    }, T)
  })

  it('points to the AI settings when no provider is set up', async () => {
    installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/summary': () => ({ summary: null, ai: { available: false, requiresPreview: false, blocked: false }, hasText: true }),
    })
    const card = await openNotes()
    expect(within(card).getByRole('link', { name: 'Zu den KI-Einstellungen' })).toHaveAttribute('href', '/settings?tab=module-ai')
    expect(within(card).queryByRole('button', { name: 'Zusammenfassen' })).toBeNull()
  })
})
