import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { NoteRead } from '@/core/notes'
import { demoPerson, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { labValue } from './testData'

const first = labValue('first', { verifiedAt: '2026-04-02T10:00:00Z' })
const second = labValue('second', { verifiedAt: first.verifiedAt, valueNum: 13.5, labName: 'Demolabor B' })
const saved: NoteRead = {
  id: 'n1', personId: 'p1', targetType: 'observation', targetId: 'second', anchor: null, level: 'info',
  text: 'Befund beim Termin besprechen', tags: ['Laborempfehlung'], version: 1, createdBy: 'u1',
  createdAt: '2026-04-03T10:00:00Z', updatedAt: '2026-04-03T10:00:00Z', targetLabel: null, targetUrl: null,
}

describe('lab recommendations', () => {
  it('creates a recommendation for the selected same-day measurement and reopens it for editing', { timeout: 30000 }, async () => {
    let notes: NoteRead[] = []
    const api = installFakeApi({
      'GET /api/v1/labs/values': ({ query }) => {
        if (query.get('verified') !== 'true') return { items: [], total: 0 }
        return { items: query.get('offset') === '0' ? [first] : [second], total: 2 }
      },
      'GET /api/v1/notes': ({ query }) => {
        expect(query.get('person_id')).toBe('p1')
        expect(query.get('target_type')).toBe('observation')
        expect(query.get('tag')).toBe('Laborempfehlung')
        return { items: notes, total: notes.length }
      },
      'POST /api/v1/notes': ({ body }) => {
        notes = [{ ...saved, ...body as Partial<NoteRead> }]
        return notes[0]
      },
      'PATCH /api/v1/notes/n1': ({ body }) => {
        notes = [{ ...notes[0], ...body as Partial<NoteRead>, version: 2 }]
        return notes[0]
      },
    })
    const path = '/labs?tab=recommendations'
    const { unmount } = renderApp(path)
    fireEvent.change(await screen.findByRole('combobox', { name: 'Parameter' }), { target: { value: 'hb' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Messung' }), { target: { value: 'second' } })
    fireEvent.change(screen.getByRole('textbox', { name: 'Deine Empfehlung' }), { target: { value: saved.text } })
    fireEvent.click(screen.getByRole('button', { name: 'Empfehlung speichern' }))
    await screen.findByText(saved.text, { selector: 'p' })
    expect(api.calls.find((c) => c.path === '/api/v1/notes' && c.method === 'POST')?.body)
      .toMatchObject({ targetType: 'observation', targetId: 'second', text: saved.text, tags: ['Laborempfehlung'] })
    unmount()

    renderApp(`${path}&observation=second`)
    expect(await screen.findByRole('link', { name: 'Hämoglobin' })).toHaveAttribute('href', '/labs/hb?observation=second')
    expect(screen.getByRole('combobox', { name: 'Messung' })).toHaveValue('second')
    fireEvent.click(screen.getByRole('button', { name: 'Bearbeiten' }))
    const existing = screen.getByDisplayValue(saved.text)
    fireEvent.change(existing, { target: { value: 'Im Gespräch ergänzt' } })
    fireEvent.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PATCH')?.body).toEqual({ version: 1, text: 'Im Gespräch ergänzt' }))
    expect(await screen.findByText('Im Gespräch ergänzt', { selector: 'p' })).toBeVisible()
  })

  it('retains the text for unavailable measurements and lets a reader load more without writing', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/persons': () => ({ items: [{ ...demoPerson, canWrite: false }], total: 1 }),
      'GET /api/v1/labs/values': () => ({ items: [], total: 0 }),
      'GET /api/v1/notes': ({ query }) => ({
        items: query.get('offset') === '0' ? [saved] : [{ ...saved, id: 'older', text: 'Ältere Empfehlung' }], total: 2,
      }),
    })
    renderApp('/labs?tab=recommendations')
    expect(await screen.findByText(saved.text)).toBeVisible()
    expect(screen.getByText('Zugehöriger Messwert nicht verfügbar')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Mehr laden' }))
    expect(await screen.findByText('Ältere Empfehlung')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Bearbeiten' })).toBeNull()
    expect(screen.queryByRole('textbox', { name: 'Deine Empfehlung' })).toBeNull()
    expect(api.calls.filter((call) => call.path.includes('/notes') && call.method !== 'GET')).toHaveLength(0)
  })
})
