import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { JournalEvent } from './api'
import { eventTouchesDay, rangeBounds, shiftLocalDay, toLocalInput, weekStart } from './time'

const START = '2026-03-12T10:00:00Z'
const END = '2026-03-12T10:30:00Z'
const example: JournalEvent = {
  id: 'event-demo', personId: 'p1', title: 'Synthetischer Spaziergang', kind: 'sport', startAt: START, endAt: END,
  description: 'Nur Beispieldaten', tags: ['Beispiel'], source: 'manual', sourceRef: null, documents: [], details: null, createdAt: START, updatedAt: START,
}
const context = { eventId: example.id, windows: [{ key: 'during', startAt: START, endAt: END, metrics: [{ code: 'heart_rate', unit: '/min', count: 2, mean: 80, min: 70, max: 90 }] }] }

describe('Gesundheitsjournal', () => {
  it('provides local calendar filtering and transparent search within displayed events', async () => {
    const api = installFakeApi({ 'GET /api/v1/journal/events': () => ({ items: [example, { ...example, id: 'event-demo-2', title: 'Synthetische Pause', tags: ['Ruhe'] }], total: 2 }) })
    renderApp('/journal?date=2026-03-12')
    expect(await screen.findByText(example.title, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Wochenübersicht' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Angezeigte Ereignisse durchsuchen'), { target: { value: 'Ruhe' } })
    expect(screen.queryByText(example.title)).not.toBeInTheDocument()
    expect(screen.getByText('Synthetische Pause')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ganze Woche' }))
    const bounds = rangeBounds('2026-03-09', '2026-03-15')
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/journal/events' && call.query.get('start') === bounds.start && call.query.get('end') === bounds.end)).toBe(true))
  })

  it('calculates week and interval coverage in local calendar time', () => {
    expect(weekStart('2026-03-12')).toBe('2026-03-09')
    expect(shiftLocalDay('2026-03-29', 1)).toBe('2026-03-30')
    const interval = { startAt: new Date('2026-03-12T20:00:00').toISOString(), endAt: new Date('2026-03-13T00:00:00').toISOString() }
    expect(eventTouchesDay(interval, '2026-03-12')).toBe(true)
    expect(eventTouchesDay(interval, '2026-03-13')).toBe(false)
  })
  it('creates a preselected interval, retaining the exact instants and scoped person', async () => {
    let rows: JournalEvent[] = []
    const api = installFakeApi({
      'GET /api/v1/journal/events': () => ({ items: rows, total: rows.length }),
      'POST /api/v1/journal/events': (call) => { rows = [{ ...example, ...(call.body as object) }]; return rows[0] },
      'GET /api/v1/journal/events/event-demo': () => rows[0] ?? example,
      'GET /api/v1/journal/events/event-demo/context': () => context,
    })
    const params = new URLSearchParams({ new: '1', start: START, end: END })
    renderApp(`/journal?${params}`)
    const dialog = await screen.findByRole('dialog', {}, { timeout: 10000 })
    expect(within(dialog).getByLabelText('Beginn')).toHaveValue(toLocalInput(START))
    expect(within(dialog).getByLabelText('Ende')).toHaveValue(toLocalInput(END))
    fireEvent.change(within(dialog).getByLabelText('Kategorie'), { target: { value: 'sport' } })
    fireEvent.change(within(dialog).getByLabelText('Titel'), { target: { value: example.title } })
    fireEvent.change(within(dialog).getByLabelText('Schlagwörter'), { target: { value: 'Sport, Test' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/journal/events')?.body).toMatchObject({ personId: 'p1', kind: 'sport', startAt: START, endAt: END, tags: ['Sport', 'Test'] }))
    expect(await screen.findByText('Messwerte rund um das Ereignis')).toBeInTheDocument()
    expect(await screen.findByText('Ø 80,0 /min')).toBeInTheDocument()
  })

  it('requires an actual time for a date-only link unless the whole day is explicitly selected', async () => {
    installFakeApi()
    renderApp('/journal?new=1&date=2026-03-12')
    const dialog = await screen.findByRole('dialog', {}, { timeout: 10000 })
    expect(within(dialog).getByLabelText('Datum')).toHaveValue('2026-03-12')
    expect(within(dialog).getByLabelText('Uhrzeit')).toHaveValue('')
    fireEvent.change(within(dialog).getByLabelText('Titel'), { target: { value: 'Synthetischer Termin' } })
    expect(within(dialog).getByRole('button', { name: 'Speichern' })).toBeDisabled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ganzen Tag markieren' }))
    expect(within(dialog).getByLabelText('Beginn')).toHaveValue('2026-03-12T00:00')
    expect(within(dialog).getByLabelText('Ende')).toHaveValue('2026-03-13T00:00')
    expect(within(dialog).getByRole('button', { name: 'Speichern' })).not.toBeDisabled()
  })

  it('filters a day-only journal link to that local calendar date', async () => {
    const api = installFakeApi({ 'GET /api/v1/journal/events': () => ({ items: [example], total: 1 }) })
    renderApp('/journal?date=2026-03-12')
    expect(await screen.findByText(example.title, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByLabelText('Von')).toHaveValue('2026-03-12')
    expect(screen.getByLabelText('Bis einschließlich')).toHaveValue('2026-03-12')
    const call = api.calls.find((item) => item.path === '/api/v1/journal/events')
    const expected = rangeBounds('2026-03-12', '2026-03-12')
    expect(call?.query.get('start')).toBe(expected.start)
    expect(call?.query.get('end')).toBe(expected.end)
  })

  it('selects imported events and permits notes and descriptive edits without overwriting import times', async () => {
    let event: JournalEvent = { ...example, source: 'import:apple-health', sourceRef: 'demo-import' }
    const api = installFakeApi({
      'GET /api/v1/journal/events': () => ({ items: [event], total: 1 }),
      'GET /api/v1/journal/events/event-demo': () => event,
      'GET /api/v1/journal/events/event-demo/context': () => context,
      'PATCH /api/v1/journal/events/event-demo': (call) => { event = { ...event, ...(call.body as object) }; return event },
      'POST /api/v1/notes': (call) => ({ id: 'n1', personId: 'p1', version: 1, createdAt: START, updatedAt: START, ...(call.body as object) }),
    })
    renderApp('/journal?event=event-demo')
    fireEvent.click(await screen.findByRole('button', { name: 'Bearbeiten' }, { timeout: 10000 }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByLabelText('Beginn')).toBeDisabled()
    expect(within(dialog).getByLabelText('Ende')).toBeDisabled()
    expect(within(dialog).getByLabelText('Kategorie')).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Titel'), { target: { value: 'Synthetisches Training' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((call) => call.method === 'PATCH')?.body).toEqual({ title: 'Synthetisches Training', description: example.description, tags: ['Beispiel'] }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    fireEvent.change(await screen.findByPlaceholderText(/Notiz schreiben/), { target: { value: 'Synthetische Notiz' } })
    fireEvent.click(screen.getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/notes')?.body).toMatchObject({ targetType: 'journal_event', targetId: 'event-demo', text: 'Synthetische Notiz' }))
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/thea/statements' && (call.body as { module?: string })?.module === 'journal')).toBe(true), { timeout: 10000 })
  })

  it('previews local activity imports before committing, with deduplication and skip counts', async () => {
    const api = installFakeApi({
      'POST /api/v1/journal/import/preview': () => ({ total: 2, newCount: 1, duplicateCount: 1, invalidCount: 0, ignoredCount: 2, items: [{ kind: 'sport', title: 'Beispieltraining', startAt: START, endAt: END, source: 'import:apple-health', sourceRef: 'demo', status: 'new', error: null }] }),
      'POST /api/v1/journal/import/commit': () => ({ total: 2, createdCount: 1, duplicateCount: 1, invalidCount: 0, ignoredCount: 2 }),
    })
    renderApp('/journal')
    fireEvent.click(await screen.findByRole('button', { name: 'Aktivitäten importieren' }, { timeout: 10000 }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('button', { name: /Ereignisse übernehmen/ })).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Exportdatei'), { target: { files: [new File(['<HealthData />'], 'demo.xml', { type: 'text/xml' })] } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Vorschau prüfen' }))
    expect(await within(dialog).findByText('Beispieltraining')).toBeInTheDocument()
    expect(api.calls.some((call) => call.path === '/api/v1/journal/import/commit')).toBe(false)
    fireEvent.click(within(dialog).getByRole('button', { name: '1 Ereignis übernehmen' }))
    expect(await within(dialog).findByText('Import abgeschlossen')).toBeInTheDocument()
    const preview = api.calls.find((call) => call.path === '/api/v1/journal/import/preview')
    expect(String(preview?.body)).toContain('name="person_id"')
    expect(String(preview?.body)).toContain('p1')
  })
})
