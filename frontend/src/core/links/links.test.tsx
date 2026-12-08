/** <LinkedItems> + LinkDialog: list grouped by relation, create a link via search, remove with undo. */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { AppProviders } from '@/App'
import { createQueryClient } from '@/core/api'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { LinkedItems } from './index'

const T = { timeout: 10000 }

const items = [
  {
    linkId: 'l1', relation: 'source', direction: 'in', type: 'condition', id: 'c1', label: 'Synthetische Diagnose',
    url: '/conditions/c1', personId: 'p1', exists: true, createdAt: '2026-03-12T10:00:00Z',
  },
  {
    linkId: 'l2', relation: 'follow_up_visit', direction: 'out', type: 'document', id: 'd7', label: 'document',
    url: null, personId: 'p1', exists: false, createdAt: '2026-03-12T10:00:00Z',
  },
]

function renderLinked(canWrite = true) {
  return render(
    <AppProviders client={createQueryClient()}>
      <MemoryRouter>
        <LinkedItems type="document" id="d1" canWrite={canWrite} personId="p1" />
      </MemoryRouter>
    </AppProviders>,
  )
}

describe('linked items', { timeout: 30000 }, () => {
  it('lists links grouped by relation and marks missing targets', async () => {
    const api = installFakeApi({ 'GET /api/v1/links/items': () => ({ items, total: 2 }) })
    renderLinked(false)
    expect(await screen.findByRole('link', { name: 'Synthetische Diagnose' }, T)).toHaveAttribute('href', '/conditions/c1')
    expect(screen.getByText('Quelle')).toBeInTheDocument()
    expect(screen.getByText('follow_up_visit')).toBeInTheDocument() // unknown relation: raw verb
    expect(screen.getByText(/nicht mehr vorhanden/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Verknüpfen' })).not.toBeInTheDocument()
    const call = api.calls.find((c) => c.path === '/api/v1/links/items')
    expect(call?.query.get('type')).toBe('document')
    expect(call?.query.get('id')).toBe('d1')
  })

  it('creates a link through the search dialog', async () => {
    let created: unknown = null
    const api = installFakeApi({
      'GET /api/v1/links/items': () => ({ items: [], total: 0 }),
      'GET /api/v1/search': (call: FakeCall) => ({
        items:
          (call.query.get('q') ?? '').length >= 2
            ? [
                { module: 'documents', type: 'document', id: 'd1', personId: 'p1', title: 'Dieses Dokument', snippet: null, at: null, url: '/documents/d1', score: 1 },
                { module: 'conditions', type: 'condition', id: 'c9', personId: 'p1', title: 'Synthetischer Befund', snippet: 'Kurzer Ausschnitt', at: '2026-01-10T12:00:00Z', url: '/conditions/c9', score: 0.8 },
              ]
            : [],
        total: 2,
      }),
      'POST /api/v1/links': (call: FakeCall) => {
        created = call.body
        return { id: 'l9', personId: 'p1', fromType: 'condition', fromId: 'c9', toType: 'document', toId: 'd1', relation: 'source', createdAt: '2026-03-12T10:00:00Z' }
      },
    })
    renderLinked()
    expect(await screen.findByText('Noch nichts verknüpft.', {}, T)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Verknüpfen' }))
    const dialog = await screen.findByRole('dialog', {}, T)
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Eintrag suchen …' }), 'befund')
    const hit = await within(dialog).findByRole('button', { name: /Synthetischer Befund/ }, T)
    expect(within(dialog).queryByRole('button', { name: /Dieses Dokument/ })).not.toBeInTheDocument() // never itself
    expect(within(dialog).getByText('Diagnosen', { exact: false })).toBeInTheDocument()
    await userEvent.click(hit)
    await userEvent.selectOptions(within(dialog).getByLabelText('Beziehung'), 'source')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Ziel → dieser Eintrag' }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Verknüpfen' }))
    await waitFor(() => expect(created).toEqual({ fromType: 'condition', fromId: 'c9', toType: 'document', toId: 'd1', relation: 'source' }), T)
    expect(api.calls.find((c) => c.path === '/api/v1/search')?.query.get('person_id')).toBe('p1')
    expect(await screen.findByText('Verknüpft.', {}, T)).toBeInTheDocument()
  })

  it('shows server refusals translated', async () => {
    installFakeApi({
      'GET /api/v1/links/items': () => ({ items: [], total: 0 }),
      'GET /api/v1/search': () => ({
        items: [{ module: 'notes', type: 'note', id: 'n1', personId: 'p1', title: 'Notiz', snippet: null, at: null, url: null, score: 1 }],
        total: 1,
      }),
      'POST /api/v1/links': () =>
        new Response(JSON.stringify({ detail: { code: 'cross_person_link', message: 'no' } }), {
          status: 400,
          headers: { 'Content-Type': 'application/json' },
        }),
    })
    renderLinked()
    await userEvent.click(await screen.findByRole('button', { name: 'Verknüpfen' }, T))
    const dialog = await screen.findByRole('dialog', {}, T)
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Eintrag suchen …' }), 'no')
    await userEvent.click(await within(dialog).findByRole('button', { name: /Notiz/ }, T))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Verknüpfen' }))
    expect(await within(dialog).findByText('Einträge verschiedener Personen lassen sich nicht verknüpfen.', {}, T)).toBeInTheDocument()
  })

  it('removes a link and offers undo', async () => {
    let list = [items[0]]
    const api = installFakeApi({
      'GET /api/v1/links/items': () => ({ items: list, total: list.length }),
      'DELETE /api/v1/links/l1': () => {
        list = []
        return null
      },
      'POST /api/v1/links': (call: FakeCall) => ({ id: 'l1b', ...(call.body as object), personId: 'p1', createdAt: '2026-03-12T10:00:00Z' }),
    })
    renderLinked()
    await userEvent.click(await screen.findByRole('button', { name: 'Verknüpfung zu „Synthetische Diagnose“ entfernen' }, T))
    expect(await screen.findByText('Verknüpfung entfernt.', {}, T)).toBeInTheDocument()
    expect(api.calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/links/l1')).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Rückgängig' }))
    await waitFor(
      () =>
        expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/links')?.body).toEqual({
          fromType: 'condition',
          fromId: 'c1',
          toType: 'document',
          toId: 'd1',
          relation: 'source',
        }),
      T,
    )
  })
})
