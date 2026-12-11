import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '@/core/api'
import { ToastProvider } from '@/core/ui'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { anchorLabel, parseTags, type NoteRead } from './model'
import { NotesPanel, type NotesPanelProps } from './NotesPanel'
import i18n from 'i18next'

function note(id: string, extra: Partial<NoteRead> = {}): NoteRead {
  return {
    id,
    personId: 'p1',
    targetType: 'document',
    targetId: 'd1',
    anchor: null,
    text: `Synthetische Notiz ${id}`,
    level: 'info',
    tags: [],
    version: 1,
    createdBy: 'u1',
    createdAt: '2026-11-01T10:00:00Z',
    updatedAt: '2026-11-01T10:00:00Z',
    targetLabel: null,
    targetUrl: null,
    ...extra,
  }
}

function renderPanel(props: Partial<NotesPanelProps> = {}) {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter>
        <ToastProvider>
          <NotesPanel targetType="document" targetId="d1" canWrite {...props} />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const conflictResponse = (current: NoteRead) =>
  new Response(JSON.stringify({ detail: { code: 'version_conflict', message: 'changed', current } }), {
    status: 409,
    headers: { 'Content-Type': 'application/json' },
  })

describe('notes helpers', () => {
  it('parses tags like the backend', () => {
    expect(parseTags(' arztfrage, Termin ,ARZTFRAGE,, ')).toEqual({ tags: ['arztfrage', 'Termin'], error: null })
    expect(parseTags('x'.repeat(41)).error).toBe('tooLong')
    expect(parseTags(Array.from({ length: 13 }, (_, i) => `t${i}`).join(',')).error).toBe('tooMany')
  })

  it('labels anchors', () => {
    const t = i18n.getFixedT('de')
    expect(anchorLabel({ page: 3 }, t)).toBe('Seite 3')
    expect(anchorLabel({ slice: 12, x: 0.4, y: 0.6 }, t)).toBe('Schicht 12 · 40 % / 60 %')
    expect(anchorLabel({ sop: 'abc' }, t)).toBe('sop: abc')
    expect(anchorLabel(null, t)).toBeNull()
  })
})

describe('NotesPanel', () => {
  it('does not carry an unsaved draft to a different medical record', async () => {
    const api = installFakeApi({ 'GET /api/v1/notes': () => ({ items: [], total: 0 }) })
    const client = createQueryClient()
    const panel = (id: string) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ToastProvider><NotesPanel targetType="document" targetId={id} canWrite /></ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )
    const { rerender } = render(panel('document-a'))
    await screen.findByText('Noch keine Notizen')
    const draft = screen.getByRole('textbox', { name: /Notiz schreiben/ })
    fireEvent.change(draft, { target: { value: 'Nur zu Dokument A' } })
    rerender(panel('document-b'))
    expect(screen.getByRole('textbox', { name: /Notiz schreiben/ })).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Notiz speichern' })).toBeDisabled()
    await waitFor(() => expect(api.calls.some((c) => c.query.get('target_id') === 'document-b')).toBe(true))
  })
  it('creates a note with level and tags', { timeout: 20000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/notes': () => ({ items: [], total: 0 }),
      'POST /api/v1/notes': (call) => note('new', call.body as Partial<NoteRead>),
    })
    renderPanel({ anchor: { page: 2 } })
    expect(await screen.findByText('Noch keine Notizen')).toBeInTheDocument()
    fireEvent.change(screen.getByPlaceholderText('Notiz schreiben …'), { target: { value: 'Beim Termin nachfragen' } })
    fireEvent.change(screen.getByLabelText('Stufe'), { target: { value: 'flagged' } })
    fireEvent.change(screen.getByLabelText(/Tags/), { target: { value: 'arztfrage, Termin, arztfrage' } })
    fireEvent.click(screen.getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/notes')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST')!
    expect(post.body).toEqual({
      text: 'Beim Termin nachfragen',
      level: 'flagged',
      tags: ['arztfrage', 'Termin'],
      targetType: 'document',
      targetId: 'd1',
      anchor: { page: 2 },
    })
  })

  it('rejects invalid tags inline', { timeout: 20000 }, async () => {
    installFakeApi({ 'GET /api/v1/notes': () => ({ items: [], total: 0 }) })
    renderPanel()
    await screen.findByText('Noch keine Notizen')
    fireEvent.change(screen.getByPlaceholderText('Notiz schreiben …'), { target: { value: 'Text' } })
    fireEvent.change(screen.getByLabelText(/Tags/), { target: { value: 'y'.repeat(41) } })
    expect(screen.getByRole('alert')).toHaveTextContent('bis zu 40 Zeichen')
    expect(screen.getByRole('button', { name: 'Notiz speichern' })).toBeDisabled()
  })

  it('shows level, tags and anchor; anchor clicks call back', { timeout: 20000 }, async () => {
    installFakeApi({
      'GET /api/v1/notes': () => ({
        items: [note('a', { level: 'flagged', tags: ['arztfrage'], anchor: { page: 3 } })],
        total: 1,
      }),
    })
    const onAnchorClick = vi.fn()
    renderPanel({ onAnchorClick })
    expect(await screen.findByText('Synthetische Notiz a')).toBeInTheDocument()
    expect(screen.getByText('Auffällig', { selector: '.badge' })).toHaveClass('badge', 'warn')
    expect(screen.getByText('arztfrage')).toHaveClass('badge')
    fireEvent.click(screen.getByRole('button', { name: 'An: Seite 3' }))
    expect(onAnchorClick).toHaveBeenCalledWith({ page: 3 })
  })

  it('resolves a 409 conflict with "Meine behalten"', { timeout: 20000 }, async () => {
    const server = note('a', { text: 'Fassung vom Handy', version: 3, level: 'interesting', updatedAt: '2026-11-02T08:00:00Z' })
    let patches = 0
    const api = installFakeApi({
      'GET /api/v1/notes': () => ({ items: [note('a')], total: 1 }),
      'PATCH /api/v1/notes/a': (call: FakeCall) => {
        patches += 1
        if (patches === 1) return conflictResponse(server)
        return note('a', { ...(call.body as Partial<NoteRead>), version: 4 })
      },
    })
    renderPanel()
    await screen.findByText('Synthetische Notiz a')
    fireEvent.click(screen.getByRole('button', { name: 'Notiz bearbeiten' }))
    const form = screen.getByRole('form', { name: 'Notiz bearbeiten' })
    fireEvent.change(within(form).getByPlaceholderText('Notiz schreiben …'), { target: { value: 'Meine Änderung' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))

    const box = await screen.findByText('Die Notiz wurde inzwischen woanders geändert. Welche Fassung soll gelten?')
    const conflict = box.closest('.notes-conflict') as HTMLElement
    expect(within(conflict).getByText('Deine Fassung')).toBeInTheDocument()
    expect(within(conflict).getByText('Zuletzt gespeichert')).toBeInTheDocument()
    expect(within(conflict).getByText('Fassung vom Handy')).toBeInTheDocument()
    expect(within(conflict).getByText('Meine Änderung')).toBeInTheDocument()

    fireEvent.click(within(conflict).getByRole('button', { name: 'Meine behalten' }))
    await waitFor(() => expect(patches).toBe(2))
    const patchesSent = api.calls.filter((c) => c.method === 'PATCH')
    expect(patchesSent[0].body).toMatchObject({ version: 1, text: 'Meine Änderung' })
    expect(patchesSent[1].body).toMatchObject({ version: 3, text: 'Meine Änderung', level: 'info' })
    await waitFor(() => expect(screen.queryByText('Deine Fassung')).not.toBeInTheDocument())
  })

  it('"Gespeicherte übernehmen" discards the edit; delete sends the version', { timeout: 20000 }, async () => {
    const server = note('a', { text: 'Gespeicherte Fassung', version: 2 })
    const api = installFakeApi({
      'GET /api/v1/notes': () => ({ items: [note('a')], total: 1 }),
      'PATCH /api/v1/notes/a': () => conflictResponse(server),
      'DELETE /api/v1/notes/a': () => new Response(null, { status: 204 }),
    })
    renderPanel()
    await screen.findByText('Synthetische Notiz a')
    fireEvent.click(screen.getByRole('button', { name: 'Notiz bearbeiten' }))
    fireEvent.change(screen.getAllByPlaceholderText('Notiz schreiben …')[0], { target: { value: 'Verworfen' } })
    fireEvent.click(screen.getByRole('button', { name: 'Speichern' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Gespeicherte übernehmen' }))
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Notiz bearbeiten' })).not.toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Notiz löschen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE')).toBe(true))
    expect(api.calls.find((c) => c.method === 'DELETE')?.query.get('version')).toBe('1')
  })

  it('offers level and tag filters for many notes', { timeout: 20000 }, async () => {
    installFakeApi({
      'GET /api/v1/notes': () => ({
        items: [
          ...Array.from({ length: 5 }, (_, i) => note(`i${i}`)),
          note('f1', { level: 'flagged', text: 'Auffällige Notiz', tags: ['termin'] }),
        ],
        total: 6,
      }),
    })
    renderPanel()
    await screen.findByText('Auffällige Notiz')
    const filters = screen.getByRole('group', { name: 'Notizen filtern' })
    fireEvent.click(within(filters).getByRole('button', { name: /Auffällig/ }))
    await waitFor(() => expect(screen.queryByText('Synthetische Notiz i0')).not.toBeInTheDocument())
    expect(screen.getByText('Auffällige Notiz')).toBeInTheDocument()
  })
})
