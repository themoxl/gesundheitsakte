/** Document tree on the detail page: folders by kind/year, filter, current document, switching, preferences. */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { readTreePrefs, TREE_STORAGE_KEY } from './DocumentTree'
import { fakeDocument } from './testData'

const T = { timeout: 10000 }

const docs = [
  fakeDocument({ id: 'd1', title: 'Synthetischer Laborbefund', documentDate: '2026-03-12', mime: 'image/png', pageCount: 1 }),
  fakeDocument({ id: 'd2', title: 'Synthetischer Arztbrief', kind: 'letter', documentDate: '2025-07-01', mime: 'image/png', pageCount: 1 }),
  fakeDocument({ id: 'd3', title: 'Älterer Laborbefund', documentDate: '2024-01-15', mime: 'image/png', pageCount: 1 }),
  fakeDocument({ id: 'd4', title: '', originalFilename: 'scan.png', kind: 'other', documentDate: null, createdAt: '2026-02-02T08:00:00Z', mime: 'image/png', pageCount: 1 }),
]

function setup() {
  return installFakeApi({
    'GET /api/v1/documents': () => ({ items: docs, total: docs.length }),
    'GET /api/v1/documents/*': (call) => {
      const id = call.path.split('/')[4]
      const doc = docs.find((d) => d.id === id)
      return doc ? { ...doc, fileUrl: `/api/v1/documents/${id}/file`, pages: [] } : new Response('{}', { status: 404 })
    },
  })
}

const tree = () => screen.findByRole('navigation', { name: 'Dokumente' }, T)

describe('document tree', { timeout: 30000 }, () => {
  it('groups by kind, marks the current document and switches documents', async () => {
    const api = setup()
    const { router } = renderApp('/documents/d1')
    const nav = await tree()
    const labs = await within(nav).findByRole('button', { name: /Laborbefund\s*2/ }, T)
    expect(labs).toHaveAttribute('aria-expanded', 'true')
    expect(within(nav).getByRole('button', { name: /Arztbrief\s*1/ })).toBeInTheDocument()
    expect(within(nav).getByRole('button', { name: /Sonstiges\s*1/ })).toBeInTheDocument()

    const current = within(nav).getByRole('link', { name: /Synthetischer Laborbefund/ })
    expect(current).toHaveAttribute('aria-current', 'page')
    // newest first inside a folder
    const labLinks = within(nav).getAllByRole('link').map((a) => a.getAttribute('href'))
    expect(labLinks.indexOf('/documents/d1')).toBeLessThan(labLinks.indexOf('/documents/d3'))
    // no document date: upload date is shown as such
    expect(within(nav).getByText('hochgeladen 02.02.2026')).toBeInTheDocument()

    await userEvent.click(within(nav).getByRole('link', { name: /Synthetischer Arztbrief/ }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/documents/d2'), T)
    expect(await screen.findByRole('heading', { level: 1, name: 'Synthetischer Arztbrief' }, T)).toBeInTheDocument()
    expect(within(await tree()).getByRole('link', { name: /Synthetischer Arztbrief/ })).toHaveAttribute('aria-current', 'page')
    expect(api.calls.some((c) => c.path === '/api/v1/documents' && c.query.get('person_id') === 'p1')).toBe(true)
  })

  it('groups by year, filters and remembers collapsed folders', async () => {
    setup()
    renderApp('/documents/d1')
    const nav = await tree()
    await within(nav).findByRole('link', { name: /Synthetischer Arztbrief/ }, T)

    await userEvent.click(within(nav).getByRole('button', { name: 'Jahr' }))
    const year2026 = within(nav).getByRole('button', { name: /2026\s*2/ })
    const year2024 = within(nav).getByRole('button', { name: /2024\s*1/ })
    expect(within(nav).getByRole('button', { name: /2025\s*1/ })).toBeInTheDocument()
    expect(within(nav).getByText('15.01.2024 · Laborbefund')).toBeInTheDocument()
    expect(year2026).toHaveAttribute('aria-expanded', 'true')

    await userEvent.click(year2024)
    expect(year2024).toHaveAttribute('aria-expanded', 'false')
    expect(within(nav).queryByRole('link', { name: /Älterer Laborbefund/ })).not.toBeInTheDocument()
    expect(readTreePrefs()).toMatchObject({ group: 'year', collapsed: ['year:2024'] })

    // filtering is accent-insensitive and opens every folder with hits
    await userEvent.type(within(nav).getByRole('textbox', { name: 'Dokumente filtern …' }), 'alterer')
    expect(within(nav).getByRole('link', { name: /Älterer Laborbefund/ })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: /Synthetischer Arztbrief/ })).not.toBeInTheDocument()
    await userEvent.clear(within(nav).getByRole('textbox', { name: 'Dokumente filtern …' }))
    await userEvent.type(within(nav).getByRole('textbox', { name: 'Dokumente filtern …' }), 'gibt es nicht')
    expect(within(nav).getByText('Kein Dokument passt zum Filter')).toBeInTheDocument()
  })

  it('reopens the folder of the current document', async () => {
    localStorage.setItem(TREE_STORAGE_KEY, JSON.stringify({ group: 'kind', open: true, collapsed: ['kind:letter', 'kind:other'] }))
    setup()
    renderApp('/documents/d2')
    const nav = await tree()
    const letters = await within(nav).findByRole('button', { name: /Arztbrief\s*1/ }, T)
    await waitFor(() => expect(letters).toHaveAttribute('aria-expanded', 'true'), T)
    expect(within(nav).getByRole('button', { name: /Sonstiges\s*1/ })).toHaveAttribute('aria-expanded', 'false')
    expect(readTreePrefs().collapsed).toEqual(['kind:other'])
  })

  it('hides and shows the tree from the page actions and remembers it', async () => {
    setup()
    renderApp('/documents/d1')
    await tree()
    await userEvent.click(screen.getByRole('button', { name: 'Dokumentbaum ausblenden', pressed: true }))
    await waitFor(() => expect(screen.queryByRole('navigation', { name: 'Dokumente' })).not.toBeInTheDocument(), T)
    expect(readTreePrefs().open).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Dokumentbaum einblenden' }))
    expect(await tree()).toBeInTheDocument()
    expect(readTreePrefs().open).toBe(true)
  })

  it('falls back to defaults for broken stored preferences', () => {
    localStorage.setItem(TREE_STORAGE_KEY, '{kaputt')
    expect(readTreePrefs()).toEqual({ group: 'kind', open: true, collapsed: [] })
    localStorage.setItem(TREE_STORAGE_KEY, JSON.stringify({ group: 'spalte', open: 'ja', collapsed: [1, 'kind:letter'] }))
    expect(readTreePrefs()).toEqual({ group: 'kind', open: true, collapsed: ['kind:letter'] })
  })
})
