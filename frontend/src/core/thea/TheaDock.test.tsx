import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { AuthProvider } from '@/core/auth/AuthProvider'
import { PersonProvider } from '@/core/persons/PersonProvider'
import { installFakeApi, type FakeHandler } from '@/test/fakeApi'
import { parseSse } from './api'
import { TheaDock } from './TheaDock'
import { resetPointerForTest } from './TheaPointer'
import { TheaRoot } from './TheaRoot'
import { TheaTopbarButton } from './TheaTopbarButton'
import { useTheaContext, useTheaReader } from './useTheaContext'

const WAIT = { timeout: 10000 }

// The page can read "Foto 2" of examination pr1 in place (like the hearing page).
const reader = { starts: [] as string[], result: true }

function Page({ personId }: { personId: string }) {
  useTheaContext({ module: 'labs', screen: 'trend', personId, viewText: 'Labor › Verlauf' })
  useTheaReader({ type: 'procedure', id: 'pr1' }, {
    label: 'Foto 2',
    start: async () => {
      reader.starts.push('Foto 2')
      return reader.result
    },
  })
  return <div data-thea-ref="observation:o1">Zielwert</div>
}

function Harness({ topbar = false }: { topbar?: boolean }) {
  const [personId, setPersonId] = useState('p1')
  return (
    <QueryClientProvider client={createQueryClient()}>
      <AuthProvider>
        <PersonProvider>
          <TheaRoot>
            {topbar && <TheaTopbarButton />}
            <Page personId={personId} />
            <button type="button" onClick={() => setPersonId('p2')}>
              switch-person
            </button>
            <TheaDock />
          </TheaRoot>
        </PersonProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

function sse(events: Array<[string, unknown]>): Response {
  const text = events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('')
  return new Response(text, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const status = (ai: string) => () => ({ enabled: true, ai, provider: 'LM Studio', model: 'm', localOnly: { global: false, person: false } })

const statement = {
  id: 's1',
  kind: 'pruefhinweis',
  tone: 'beachten',
  text: 'Wert steht nicht wörtlich im Text [Q1].',
  origin: 'regel',
  module: 'labs',
  sources: [{ id: 'Q1', kind: 'document_page', ref: { type: 'document_page', id: 'd1:2', label: 'Befund' }, locator: 'Seite 2', excerpt: null }],
  target: { type: 'observation', id: 'o1', label: 'Wert' },
  actions: [],
}

const card = {
  id: 'c1', personId: 'p1', threadId: 't1', kind: 'arztfrage', title: 'Wie viel Ibuprofen?', details: null, dueAt: null,
  status: 'offen', statementId: null, resultType: null, resultId: null, createdAt: '2026-12-03T10:00:00Z', updatedAt: '2026-12-03T10:00:00Z',
}

function open(handlers: Record<string, FakeHandler> = {}, topbar = false) {
  localStorage.setItem('gesundheitsakte.thea.v1', JSON.stringify({ open: true }))
  const api = installFakeApi(handlers)
  render(<Harness topbar={topbar} />)
  return api
}

async function ask(text: string) {
  const input = await screen.findByPlaceholderText('Frag Thea …', {}, WAIT)
  await waitFor(() => expect(input).not.toBeDisabled(), WAIT)
  fireEvent.change(input, { target: { value: text } })
  fireEvent.keyDown(input, { key: 'Enter' })
}

afterEach(() => resetPointerForTest())

describe('Thea dock', () => {
  it('Alt+T opens the docked panel and closes it again', async () => {
    installFakeApi()
    render(<Harness />)
    expect(await screen.findByRole('button', { name: 'Thea öffnen' })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 't', code: 'KeyT', altKey: true })
    expect(await screen.findByRole('complementary', { name: 'Thea' })).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('data-thea-docked')
    fireEvent.keyDown(window, { key: 't', code: 'KeyT', altKey: true, ctrlKey: true }) // AltGr: ignored
    expect(screen.getByRole('complementary', { name: 'Thea' })).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 't', code: 'KeyT', altKey: true })
    await waitFor(() => expect(document.documentElement).not.toHaveAttribute('data-thea-docked'))
  })

  it('Escape inside the panel collapses to the pill; the handle changes the width by keyboard', async () => {
    open()
    const separator = await screen.findByRole('separator')
    expect(separator).toHaveAttribute('aria-valuenow', '420')
    fireEvent.keyDown(separator, { key: 'ArrowLeft' })
    expect(separator).toHaveAttribute('aria-valuenow', '440')
    expect(document.documentElement.style.getPropertyValue('--thea-dock-breite')).toBe('440px')
    fireEvent.keyDown(separator, { key: 'Home' })
    expect(separator).toHaveAttribute('aria-valuenow', '420')
    fireEvent.keyDown(screen.getByRole('complementary', { name: 'Thea' }), { key: 'Escape' })
    expect(await screen.findByRole('button', { name: 'Thea öffnen' })).toBeInTheDocument()
  })

  it('dismisses a statement on the server and points at its target', async () => {
    const api = open({
      'POST /api/v1/thea/statements': () => ({ statements: [statement], dataVersion: 1, ai: { state: 'off', jobId: null } }),
    })
    const text = await screen.findByText('Wert steht nicht wörtlich im Text [Q1].', {}, WAIT)
    expect(screen.getByText('Q1 · Befund · Seite 2')).toBeInTheDocument()
    fireEvent.click(text)
    await waitFor(() => expect(document.getElementById('thea-pointer')).not.toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Ausblenden' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/thea/statements/s1/dismiss')).toBe(true))
    expect(screen.queryByText('Wert steht nicht wörtlich im Text [Q1].')).not.toBeInTheDocument()
  })

  it('streams a local answer with sources and a cool warning', async () => {
    const api = open({
      'GET /api/v1/thea/status': status('lokal'),
      'POST /api/v1/thea/ask': () =>
        sse([
          ['status', { runId: 'r1', threadId: 't1', state: 'thinking', text: 'Ich schau in die Akte.' }],
          ['delta', { text: 'Dein Wert lag bei ' }],
          ['delta', { text: '**5,9 %** [Q1].' }],
          ['sources', [{ id: 'Q1', kind: 'observation', ref: { type: 'observation', id: 'o1', label: 'Laborbefund' }, locator: null, excerpt: null }]],
          ['warning', { text: 'Zahl „7,3“ nicht in der Akte gefunden – bitte nachprüfen.' }],
          ['done', { status: 'done', messageId: 'm2', threadId: 't1' }],
        ]),
    })
    expect(await screen.findByText('Hallo, ich bin Thea. Woran arbeiten wir?', {}, WAIT)).toBeInTheDocument()
    await ask('Wie war mein Wert?')
    expect(await screen.findByText('5,9 %', {}, WAIT)).toBeInTheDocument()
    expect(screen.getByText('Q1 · Laborbefund')).toBeInTheDocument()
    expect(screen.getByText('Zahl „7,3“ nicht in der Akte gefunden – bitte nachprüfen.')).toBeInTheDocument()
    expect(await screen.findByText('Fertig')).toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/api/v1/thea/ask')!
    expect(call.body).toMatchObject({ message: 'Wie war mein Wert?', context: { module: 'labs', personId: 'p1' }, previewId: null })
  })

  it('cloud: shows the egress preview before sending and sends the confirmed hash', async () => {
    const preview = {
      id: 'pv1', sha256: 'a'.repeat(64), expiresAt: '2026-12-03T10:10:00Z', purpose: 'thea.ask', personId: 'p1',
      provider: { id: 'x', name: 'Claude', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
      method: 'POST', url: 'https://api.anthropic.com/v1/messages', task: 'chat', bytes: 1200, system: 'Du bist Thea …',
      messages: [{ role: 'user', text: 'Wie war mein Wert?' }], images: [], schema: null, payloadText: '{}', requiresConfirmation: true,
    }
    const api = open({
      'GET /api/v1/thea/status': status('cloud'),
      'POST /api/v1/thea/ask/preview': () => ({ preview, threadId: 't9' }),
      'POST /api/v1/thea/ask': () => sse([['delta', { text: 'Antwort aus der Cloud.' }], ['done', { status: 'done', threadId: 't9' }]]),
    })
    await ask('Wie war mein Wert?')
    const dialog = await screen.findByTestId('egress-preview', {}, WAIT)
    expect(within(dialog).getByText('Claude')).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/thea/ask')).toBe(false)
    fireEvent.click(await within(dialog.closest('dialog')!).findByRole('button', { name: 'Senden' }, { timeout: 10000 }))
    expect(await screen.findByText('Antwort aus der Cloud.', {}, WAIT)).toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/api/v1/thea/ask')!
    expect(call.body).toMatchObject({ previewId: 'pv1', previewSha256: 'a'.repeat(64), threadId: 't9' })
  })

  it('cloud: a follow-up the server finds covered goes out without the dialog', async () => {
    const preview = {
      id: 'pv2', sha256: 'b'.repeat(64), expiresAt: '2026-12-03T10:10:00Z', purpose: 'thea.ask', personId: 'p1',
      provider: { id: 'x', name: 'Claude', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
      method: 'POST', url: 'https://api.anthropic.com/v1/messages', task: 'chat', bytes: 1200, system: 'Du bist Thea …',
      messages: [{ role: 'user', text: 'Und was heißt das?' }], images: [], schema: null, payloadText: '{}', requiresConfirmation: false,
    }
    const api = open({
      'GET /api/v1/thea/status': status('cloud'),
      'POST /api/v1/thea/ask/preview': () => ({ preview, threadId: 't9' }),
      'POST /api/v1/thea/ask': () => sse([['delta', { text: 'Folgeantwort.' }], ['done', { status: 'done', threadId: 't9' }]]),
    })
    await ask('Und was heißt das?')
    expect(await screen.findByText('Folgeantwort.', {}, WAIT)).toBeInTheDocument()
    expect(screen.queryByTestId('egress-preview')).not.toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/api/v1/thea/ask')!
    expect(call.body).toMatchObject({ previewId: 'pv2', previewSha256: 'b'.repeat(64), threadId: 't9' })
  })

  it('refusal with card: Übernehmen applies for the active person; a person switch makes open cards stale', async () => {
    const api = open({
      'GET /api/v1/thea/status': status('lokal'),
      'POST /api/v1/thea/ask': () =>
        sse([
          ['delta', { text: 'Das kann ich nicht beurteilen – das beurteilt dein Arzt oder deine Apotheke.' }],
          ['card', card],
          ['done', { status: 'refused', threadId: 't1' }],
        ]),
      'POST /api/v1/thea/cards/c1/apply': () => ({ ...card, status: 'uebernommen', resultType: 'note', resultId: 'n1' }),
    })
    await ask('Wie viel Ibuprofen darf mein Kind?')
    expect(await screen.findByText('Wie viel Ibuprofen?', {}, WAIT)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Übernehmen' }))
    expect(await screen.findByText('Übernommen')).toBeInTheDocument()
    expect(api.calls.find((c) => c.path === '/api/v1/thea/cards/c1/apply')?.body).toEqual({ personId: 'p1' })
  })

  it('a reading card that arrives starts the reading of the page in view; a cancelled preview leaves the button', async () => {
    const reading = {
      ...card, id: 'c2', kind: 'erfassen', title: 'Synthetischer Hörtest',
      targetType: 'procedure', targetId: 'pr1', targetLabel: 'Synthetischer Hörtest', targetUrl: '/procedures/pr1',
    }
    reader.starts = []
    reader.result = false // e.g. the egress preview of the photo was cancelled
    const api = open({
      'GET /api/v1/thea/status': status('lokal'),
      'POST /api/v1/thea/ask': () => sse([['delta', { text: 'Ich lese das Foto jetzt aus.' }], ['card', reading], ['done', { status: 'done', threadId: 't1' }]]),
      'POST /api/v1/thea/cards/c2/apply': () => ({ ...reading, status: 'uebernommen', resultType: 'capture', resultId: 'pr1' }),
    })
    await ask('mach doch')
    const button = await screen.findByRole('button', { name: 'Foto 2 jetzt auslesen' }, WAIT)
    expect(reader.starts).toEqual(['Foto 2'])
    expect(api.calls.some((c) => c.path === '/api/v1/thea/cards/c2/apply')).toBe(false)
    reader.result = true
    fireEvent.click(button)
    expect(await screen.findByText('Foto 2 wird ausgelesen. Danach prüfst du jeden Wert und übernimmst ihn.', {}, WAIT)).toBeInTheDocument()
    expect(reader.starts).toEqual(['Foto 2', 'Foto 2'])
    expect(api.calls.find((c) => c.path === '/api/v1/thea/cards/c2/apply')?.body).toEqual({ personId: 'p1' })
  })

  it('marks open cards as stale when the person changes', async () => {
    open({
      'GET /api/v1/thea/status': status('lokal'),
      'POST /api/v1/thea/ask': () => sse([['delta', { text: 'Das kann ich nicht beurteilen.' }], ['card', card], ['done', { status: 'refused', threadId: 't1' }]]),
    })
    await ask('Wie viel Ibuprofen darf mein Kind?')
    expect(await screen.findByRole('button', { name: 'Übernehmen' }, WAIT)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'switch-person' }))
    expect(await screen.findByText('Die Person wurde gewechselt. Dieser Vorschlag gilt nicht mehr.', {}, WAIT)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Übernehmen' })).not.toBeInTheDocument()
  })

  it('AI off disables the input with the setup hint', async () => {
    open()
    const input = await screen.findByPlaceholderText(
      'Fragen beantworte ich, sobald unter Einstellungen › KI ein Anbieter eingerichtet ist.',
      {},
      WAIT,
    )
    expect(input).toBeDisabled()
  })

  it('Thea switched off: the pill says so and a click switches Thea on', async () => {
    const api = installFakeApi({
      'GET /api/v1/thea/settings': () => ({ enabled: false, modules: {}, proactiveAi: false, aiStatements: false }),
      'PUT /api/v1/thea/settings': () => ({ enabled: true, modules: {}, proactiveAi: false, aiStatements: false }),
    })
    render(<Harness />)
    const pill = await screen.findByText('Thea · Aus – Zum Einschalten klicken', {}, WAIT)
    fireEvent.click(pill)
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/thea/settings')?.body).toEqual({ enabled: true }))
    expect(await screen.findByRole('complementary', { name: 'Thea' }, WAIT)).toBeInTheDocument()
  })

  it('starts AI statements on click when they are available (local)', async () => {
    let state = 'off'
    const api = open({
      'POST /api/v1/thea/statements': () => ({
        statements: [],
        dataVersion: 1,
        ai: { state, jobId: null },
        aiOptions: { available: true, requiresPreview: false, error: null },
      }),
      'POST /api/v1/thea/statements/ai': () => {
        state = 'queued'
        return { state: 'queued', jobId: 'j1' }
      },
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Thea genauer fragen' }, WAIT))
    expect(await screen.findByRole('button', { name: 'Thea denkt nach …' }, WAIT)).toBeDisabled()
    expect(api.calls.find((c) => c.path === '/api/v1/thea/statements/ai')?.body).toMatchObject({ previewId: null })
  })
})

describe('Thea in the top bar', () => {
  const statements = { 'POST /api/v1/thea/statements': () => ({ statements: [statement], dataVersion: 1, ai: { state: 'off', jobId: null } }) }
  const stored = () => JSON.parse(localStorage.getItem('gesundheitsakte.thea.v1') ?? '{}') as { open?: boolean; hidden?: boolean }

  it('hides the pill, counts the new statements while hidden and shows Thea again', async () => {
    installFakeApi(statements)
    render(<Harness topbar />)
    const pill = await screen.findByRole('button', { name: 'Thea öffnen' })
    expect(await within(pill).findByText('1', {}, WAIT)).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: 'Thea ausblenden' })
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(toggle.querySelector('.thea-topbar-count')).toBeNull()

    fireEvent.click(toggle)
    expect(screen.queryByRole('button', { name: 'Thea öffnen' })).not.toBeInTheDocument()
    expect(document.querySelector('[data-thea]')).toBeNull()
    const hidden = screen.getByRole('button', { name: 'Thea einblenden – 1 neuer Hinweis' })
    expect(hidden).toHaveAttribute('aria-pressed', 'false')
    expect(hidden).toHaveAttribute('title', 'Thea einblenden')
    expect(hidden.querySelector('.thea-topbar-count')).toHaveTextContent('1')
    expect(stored().hidden).toBe(true)

    fireEvent.click(hidden)
    expect(await screen.findByRole('button', { name: 'Thea öffnen' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Thea ausblenden' })).toHaveAttribute('aria-pressed', 'true')
    expect(stored().hidden).toBe(false)
  })

  it('an open dock gives its space back while hidden and comes back open', async () => {
    open(statements, true)
    expect(await screen.findByText('Wert steht nicht wörtlich im Text [Q1].', {}, WAIT)).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('data-thea-docked')

    fireEvent.click(screen.getByRole('button', { name: 'Thea ausblenden' }))
    expect(screen.queryByRole('complementary', { name: 'Thea' })).not.toBeInTheDocument()
    await waitFor(() => expect(document.documentElement).not.toHaveAttribute('data-thea-docked'))
    expect(stored()).toMatchObject({ open: true, hidden: true })

    fireEvent.click(screen.getByRole('button', { name: 'Thea einblenden – 1 neuer Hinweis' }))
    expect(await screen.findByRole('complementary', { name: 'Thea' })).toBeInTheDocument()
    expect(screen.getByText('Wert steht nicht wörtlich im Text [Q1].')).toBeInTheDocument()
    await waitFor(() => expect(document.documentElement).toHaveAttribute('data-thea-docked'))
  })

  it('Alt+T on a hidden Thea shows and opens her', async () => {
    localStorage.setItem('gesundheitsakte.thea.v1', JSON.stringify({ hidden: true }))
    installFakeApi()
    render(<Harness topbar />)
    expect(await screen.findByRole('button', { name: 'Thea einblenden' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Thea öffnen' })).not.toBeInTheDocument()
    fireEvent.keyDown(window, { key: 't', code: 'KeyT', altKey: true })
    expect(await screen.findByRole('complementary', { name: 'Thea' })).toBeInTheDocument()
    expect(document.documentElement).toHaveAttribute('data-thea-docked')
    expect(screen.getByRole('button', { name: 'Thea ausblenden' })).toBeInTheDocument()
    expect(stored()).toMatchObject({ open: true, hidden: false })
  })
})

describe('SSE parser', () => {
  it('parses complete blocks and keeps the rest', () => {
    const { events, rest } = parseSse('event: delta\ndata: {"text":"a"}\n\nevent: done\ndata: {"sta')
    expect(events).toEqual([{ event: 'delta', data: { text: 'a' } }])
    expect(rest).toBe('event: done\ndata: {"sta')
  })
})
