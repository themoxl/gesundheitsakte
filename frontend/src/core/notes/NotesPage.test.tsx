import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { NoteRead } from './model'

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
    targetLabel: 'Synthetischer Arztbrief',
    targetUrl: '/documents/d1',
    ...extra,
  }
}

const notes = [note('n1', { level: 'flagged', tags: ['arztfrage'] }), note('n2', { text: 'Zweite Notiz', targetLabel: null, targetType: 'person', targetUrl: '/persons/p1' })]

describe('notes page', () => {
  it('lets the active person create a general note directly', async () => {
    const api = installFakeApi({
      'GET /api/v1/notes': () => ({ items: [], total: 0 }),
      'GET /api/v1/notes/tags': () => [],
      'POST /api/v1/notes': (call) => note('general', { ...(call.body as Partial<NoteRead>) }),
    })
    renderApp('/notes?new=1')
    const form = await screen.findByRole('form', { name: 'Neue Notiz' }, { timeout: 10000 })
    expect(screen.getByRole('heading', { name: 'Neue Notiz für Demo Kind' })).toBeInTheDocument()
    fireEvent.change(within(form).getByRole('textbox', { name: /Notiz schreiben/ }), { target: { value: 'Frage für nächsten Termin' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/notes')?.body).toMatchObject({
      targetType: 'person', targetId: 'p1', text: 'Frage für nächsten Termin',
    }))
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Neue Notiz' })).not.toBeInTheDocument())
  })
  it('lists notes with targets, filters by level/tag/text and has a nav entry', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/notes': () => ({ items: notes, total: 2 }),
      'GET /api/v1/notes/counts': () => ({ total: 2, info: 1, interesting: 0, flagged: 1 }),
      'GET /api/v1/notes/tags': () => [{ tag: 'arztfrage', count: 1 }],
    })
    renderApp('/notes')
    expect(await screen.findByRole('heading', { level: 1, name: 'Notizen' }, { timeout: 15000 })).toBeInTheDocument()
    expect(await screen.findByText('Synthetische Notiz n1')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Zum Eintrag: Synthetischer Arztbrief' })).toHaveAttribute('href', '/documents/d1')
    expect(screen.getByRole('link', { name: 'Zum Eintrag: Person' })).toHaveAttribute('href', '/persons/p1')
    const nav = screen.getByRole('navigation', { name: 'Menü' })
    expect(within(nav).getByRole('link', { name: /Notizen/ })).toHaveAttribute('href', '/notes')

    const list = api.calls.find((c) => c.path === '/api/v1/notes')!
    expect(list.query.get('resolve')).toBe('true')
    expect(list.query.get('order')).toBe('newest')
    expect(list.query.get('person_id')).toBe('p1')

    fireEvent.click(screen.getByRole('button', { name: /Auffällig/ }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('level') === 'flagged')).toBe(true))

    fireEvent.change(screen.getByLabelText('Nach Tag filtern'), { target: { value: 'arztfrage' } })
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('tag') === 'arztfrage')).toBe(true))

    fireEvent.change(screen.getByLabelText('In Notizen suchen …'), { target: { value: 'Termin' } })
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('q') === 'Termin')).toBe(true), { timeout: 10000 })

    fireEvent.click(screen.getByRole('button', { name: 'Alle Personen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes/counts' && !c.query.get('person_id'))).toBe(true))
  })

  it('highlights the note from ?note= across all persons and loads more pages', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/notes': (call) =>
        call.query.get('offset') === '2' ? { items: [note('n9', { text: 'Ältere Notiz' })], total: 3 } : { items: notes, total: 3 },
      'GET /api/v1/notes/counts': () => ({ total: 3, info: 2, interesting: 0, flagged: 1 }),
      'GET /api/v1/notes/tags': () => [],
    })
    renderApp('/notes?note=n2')
    const text = await screen.findByText('Zweite Notiz', {}, { timeout: 15000 })
    const card = text.closest('li') as HTMLElement
    expect(card).toHaveClass('is-highlighted')
    expect(card).toHaveAttribute('aria-current', 'true')
    expect(api.calls.find((c) => c.path === '/api/v1/notes')?.query.get('person_id')).toBeNull()
    expect(within(card).getByText('Demo Kind')).toHaveClass('badge', 'person')

    fireEvent.click(screen.getByRole('button', { name: 'Mehr laden' }))
    expect(await screen.findByText('Ältere Notiz')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Mehr laden' })).not.toBeInTheDocument())
  })
})
