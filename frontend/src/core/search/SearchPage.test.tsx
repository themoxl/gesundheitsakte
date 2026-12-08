import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { groupHits, highlightParts, queryTerms } from './api'
import { TopbarSearch } from './TopbarSearch'

const T = { timeout: 10000 }
const LONG = { timeout: 30000 }

const hits = [
  { module: 'documents', type: 'document', id: 'd1', personId: 'p1', title: 'Laborbefund Synthetik', snippet: 'S. 2: Werte vom Synthetik-Labor', at: '2026-03-12T12:00:00Z', url: '/zz-documents/d1?page=2', score: 0.9 },
  { module: 'notes', type: 'note', id: 'n1', personId: 'p1', title: 'Labor-Frage notiert', snippet: null, at: null, url: '/zz-notes?note=n1', score: 0.7 },
  { module: 'documents', type: 'document', id: 'd2', personId: 'p1', title: 'Zweiter Laborbefund', snippet: null, at: null, url: '/zz-documents/d2', score: 0.5 },
]

function fake() {
  return installFakeApi({
    'GET /api/v1/search': (call) => {
      const q = (call.query.get('q') ?? '').toLowerCase()
      const items = q.startsWith('lab') ? hits.slice(0, Number(call.query.get('limit') ?? 100)) : []
      return { items, total: items.length }
    },
    'POST /api/v1/search/reindex': () => ({ documents: 3, notes: 1 }),
  })
}

describe('search helpers', () => {
  it('folds diacritics and only marks word starts like the FTS5 index', () => {
    expect(queryTerms('Hämo LABOR')).toEqual(['hamo', 'labor'])
    expect(highlightParts('Hämoglobin-Wert', ['hamo'])).toEqual([
      { text: 'Hämo', match: true },
      { text: 'globin-Wert', match: false },
    ])
    expect(highlightParts('Pflegelabor', ['labor'])).toEqual([{ text: 'Pflegelabor', match: false }])
    expect(groupHits(hits).map((g) => [g.module, g.hits.length])).toEqual([
      ['documents', 2],
      ['notes', 1],
    ])
  })
})

describe('search page', () => {
  it('groups results by module, highlights the query and opens the active hit with Enter', LONG, async () => {
    fake()
    const { router } = renderApp('/search?q=labor')
    expect(await screen.findByRole('heading', { level: 1, name: 'Suche' }, T)).toBeInTheDocument()
    const docs = await screen.findByRole('region', { name: 'Dokumente' }, T)
    expect(within(docs).getByRole('heading', { level: 2 })).toHaveTextContent(/Dokumente\s*2/)
    expect(screen.getByRole('region', { name: 'Notizen' })).toBeInTheDocument()
    const marks = document.querySelectorAll('mark.srch-mark')
    expect([...marks].map((m) => m.textContent)).toContain('Labor')
    const input = screen.getByRole('combobox', { name: /Suchbegriff/ })
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    expect(screen.getByRole('option', { selected: true })).toHaveTextContent('Zweiter Laborbefund')
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(router.state.location.pathname).toBe('/zz-documents/d2'), T)
  })

  it('searches live while typing, keeps the URL in sync and filters modules', LONG, async () => {
    const api = fake()
    const { router } = renderApp('/search')
    const input = await screen.findByRole('combobox', { name: /Suchbegriff/ }, T)
    fireEvent.change(input, { target: { value: 'lab' } })
    await waitFor(() => expect(router.state.location.search).toBe('?q=lab'), T)
    expect(await screen.findByText('3 Treffer', {}, T)).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/search' && c.query.get('q') === 'lab')).toBe(true)
    const chips = screen.getByRole('group', { name: 'Bereiche' })
    fireEvent.click(within(chips).getByRole('button', { name: /Notizen/ }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Notizen' })).not.toBeInTheDocument(), T)
    expect(screen.getByText('2 Treffer')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Suchindex neu aufbauen' }))
    expect(await screen.findByText(/Suchindex neu aufgebaut/, {}, T)).toBeInTheDocument()
  })

  it('shows a calm empty state without hits', LONG, async () => {
    fake()
    renderApp('/search?q=xyzzy')
    expect(await screen.findByText('Keine Treffer für „xyzzy“.', {}, T)).toBeInTheDocument()
  })
})

describe('top bar search', () => {
  it('shows grouped live hits and opens the active one with arrows/Enter', LONG, async () => {
    fake()
    const { router } = renderApp('/tb', [{ path: 'tb', element: <TopbarSearch hotkey={false} /> }])
    const inputs = await screen.findAllByRole('combobox', { name: 'Suchen …' }, T)
    const input = inputs[0]
    fireEvent.change(input, { target: { value: 'labor' } })
    const list = await screen.findByRole('listbox', { name: 'Suchergebnisse' }, T)
    expect(await within(list).findByText('Notizen', {}, T)).toBeInTheDocument()
    expect(within(list).getAllByRole('option')).toHaveLength(4)
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(router.state.location.pathname).toBe('/zz-documents/d1'), T)
    expect(router.state.location.search).toBe('?page=2')
  })

  it('closes with Escape and opens the full search page with Enter', LONG, async () => {
    fake()
    const { router } = renderApp('/tb', [{ path: 'tb', element: <TopbarSearch hotkey={false} /> }])
    const input = (await screen.findAllByRole('combobox', { name: 'Suchen …' }, T))[0]
    fireEvent.change(input, { target: { value: 'labor' } })
    await screen.findByRole('listbox', { name: 'Suchergebnisse' }, T)
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(screen.queryByRole('listbox', { name: 'Suchergebnisse' })).not.toBeInTheDocument()
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(router.state.location.pathname).toBe('/search'), T)
    expect(router.state.location.search).toBe('?q=labor')
  })

  it('Ctrl+K focuses the top bar search input from anywhere', LONG, async () => {
    fake()
    renderApp('/')
    expect(await screen.findByRole('heading', { level: 1, name: 'Start' }, T)).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Menü' })
    expect(within(nav).getByRole('link', { name: /Suche/ })).toHaveAttribute('href', '/search')
    const input = screen.getByRole('combobox', { name: 'Suchen …' }) // <TopbarSearch /> in the shell
    expect(document.activeElement).not.toBe(input)
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(document.activeElement).toBe(input)
  })
})
