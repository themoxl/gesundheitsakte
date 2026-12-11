import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { demoPerson, installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { TimelineEvent } from './api'

const DAY = 86_400_000
const ago = (days: number) => new Date(Date.now() - days * DAY).toISOString()
const now = new Date()
const lastMonth = (day: number) => new Date(now.getFullYear(), now.getMonth() - 1, day, 12).toISOString()

function event(id: string, days: number, extra: Partial<TimelineEvent> = {}): TimelineEvent {
  return {
    id,
    personId: 'p1',
    module: 'documents',
    kind: 'letter',
    at: ago(days),
    precision: 'date',
    end: null,
    title: `Eintrag ${id}`,
    summary: null,
    icon: null,
    color: null,
    ref: null,
    url: null,
    tags: [],
    ...extra,
  }
}

const recent = [
  event('doc1', 20, { at: lastMonth(24), title: 'Synthetischer Arztbrief', ref: { type: 'document', id: 'd1', label: 'Arztbrief' }, url: '/documents/d1' }),
  event('lab1', 40, { at: lastMonth(11), module: 'labs', kind: 'lab_report', title: 'Synthetischer Laborbefund' }),
]
const older = [event('old1', 500, { title: 'Alter Befund' })]

/** Serves events inside [start, end) like the backend. */
function rangeHandler(events: TimelineEvent[]) {
  return (call: FakeCall) => {
    const start = call.query.get('start')
    const end = call.query.get('end')
    const items = events.filter((e) => (!start || e.at >= start) && (!end || e.at < end))
    return { items, total: items.length }
  }
}

const overview = {
  total: 3,
  years: [
    { year: new Date(recent[0].at).getFullYear(), count: 2 },
    { year: new Date(ago(500)).getFullYear(), count: 1 },
  ],
  modules: [
    { module: 'documents', count: 2 },
    { module: 'labs', count: 1 },
  ],
  first: ago(500),
  last: recent[0].at,
}

describe('timeline page', () => {
  it('keeps empty calendar days between points and groups entries on the same day', { timeout: 30000 }, async () => {
    const sameDay = event('doc2', 20, { at: lastMonth(24), title: 'Zweiter Arztbrief' })
    installFakeApi({
      'GET /api/v1/timeline': rangeHandler([recent[0], sameDay, recent[1]]),
      'GET /api/v1/timeline/overview': () => ({ ...overview, first: recent[1].at }),
    })
    renderApp('/timeline')
    expect(await screen.findByText('Zweiter Arztbrief', {}, { timeout: 15000 })).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Arztbrief')).toBeInTheDocument()
    const earlier = screen.getByRole('button', { name: /11\..*1 Eintrag/ })
    const later = screen.getByRole('button', { name: /24\..*2 Einträge/ })
    const days = [...earlier.parentElement!.children]
    expect(days.indexOf(later) - days.indexOf(earlier)).toBe(13)
    expect(later).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(earlier)
    expect(earlier).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Synthetischer Laborbefund')).toBeInTheDocument()
    expect(screen.queryByText('Zweiter Arztbrief')).not.toBeInTheDocument()
  })

  it('shows the person view, filters modules and loads older entries', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/timeline': rangeHandler([...recent, ...older]),
      'GET /api/v1/timeline/overview': () => overview,
    })
    renderApp('/timeline')
    expect(await screen.findByText('Synthetischer Arztbrief', {}, { timeout: 15000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /11\..*1 Eintrag/ }))
    expect(screen.getByText('Synthetischer Laborbefund')).toBeInTheDocument()
    expect(screen.queryByText('Alter Befund')).not.toBeInTheDocument()
    const first = api.calls.find((c) => c.path === '/api/v1/timeline')
    expect(first?.query.get('person_id')).toBe('p1')
    expect(first?.query.get('end')).toBeNull()

    // module filter in the left slot
    fireEvent.click(await screen.findByRole('checkbox', { name: /Labor/ }))
    await waitFor(() => expect(screen.queryByText('Synthetischer Laborbefund')).not.toBeInTheDocument())
    expect(screen.getByText('Synthetischer Arztbrief')).toBeInTheDocument()

    // range loading: next page reaches one year further back
    fireEvent.click(screen.getByRole('button', { name: 'Ältere Einträge laden' }))
    const previousMonth = screen.getByRole('button', { name: 'Zum vorherigen Monat mit Einträgen' })
    await waitFor(() => expect(previousMonth).toBeEnabled())
    fireEvent.click(previousMonth)
    expect(await screen.findByText('Alter Befund', {}, { timeout: 10000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Zum nächsten Monat mit Einträgen' }))
    expect(screen.getByText('Synthetischer Arztbrief')).toBeInTheDocument()
    const pages = api.calls.filter((c) => c.path === '/api/v1/timeline')
    const second = pages.at(-1)!
    expect(second.query.get('end')).toBe(first?.query.get('start'))
    expect(new Date(second.query.get('start')!).getTime()).toBeLessThan(new Date(first!.query.get('start')!).getTime())
    await waitFor(() => expect(screen.getByText('Alle Einträge geladen.')).toBeInTheDocument())
  })

  it('fills details, source and notes of the selected entry', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/timeline': rangeHandler(recent),
      'GET /api/v1/timeline/overview': () => ({ ...overview, first: recent[1].at }),
    })
    renderApp('/timeline')
    const entry = await screen.findByRole('button', { name: /Synthetischer Arztbrief/ }, { timeout: 15000 })
    fireEvent.click(entry)
    expect(entry).toHaveAttribute('aria-pressed', 'true')
    const side = await screen.findByRole('complementary', { name: 'Kontext' })
    expect(within(side).getByRole('heading', { name: 'Synthetischer Arztbrief' })).toBeInTheDocument()
    expect(within(side).getByText('Arztbrief')).toBeInTheDocument()

    fireEvent.click(within(side).getByRole('tab', { name: 'Quelle' }))
    const thumb = await within(side).findByRole('img')
    expect(thumb).toHaveAttribute('src', '/api/v1/documents/d1/pages/1/thumb?width=320')

    fireEvent.click(within(side).getByRole('tab', { name: 'Notizen' }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'document' && c.query.get('target_id') === 'd1')).toBe(true),
    )
    expect(await within(side).findByText('Noch keine Notizen')).toBeInTheDocument()
  })

  it('switches to the family view with person colours and badges', { timeout: 30000 }, async () => {
    const second = { ...demoPerson, id: 'p2', displayName: 'Demo Erwachsener', slug: 'demo-erwachsener', color: 'person-4' }
    const api = installFakeApi({
      'GET /api/v1/persons': () => ({ items: [demoPerson, second], total: 2 }),
      'GET /api/v1/timeline': rangeHandler(recent),
      'GET /api/v1/timeline/overview': () => ({ ...overview, first: recent[1].at }),
      'GET /api/v1/timeline/family': rangeHandler([event('fam1', 10, { at: lastMonth(26), personId: 'p2', title: 'Eintrag Erwachsener' }), ...recent]),
    })
    renderApp('/timeline')
    await screen.findByText('Synthetischer Arztbrief', {}, { timeout: 15000 })
    fireEvent.click(screen.getByRole('button', { name: 'Familie' }))
    expect(await screen.findByText('Eintrag Erwachsener', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/timeline/family')).toBe(true)
    expect(api.calls.some((c) => c.path === '/api/v1/timeline/overview' && !c.query.get('person_id'))).toBe(true)
    const item = screen.getByText('Eintrag Erwachsener').closest('.tl-card') as HTMLElement
    expect(item.style.getPropertyValue('--tl-color')).toBe('var(--person-4)')
    expect(within(item).getByText('Demo Erwachsener')).toHaveClass('badge', 'person')
  })

  it('jumps to a year from the left slot in one request', { timeout: 30000 }, async () => {
    const api = installFakeApi({
      'GET /api/v1/timeline': rangeHandler([...recent, ...older]),
      'GET /api/v1/timeline/overview': () => overview,
    })
    renderApp('/timeline')
    await screen.findByText('Synthetischer Arztbrief', {}, { timeout: 15000 })
    const oldYear = new Date(ago(500)).getFullYear()
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${oldYear}`) }))
    expect(await screen.findByText('Alter Befund', {}, { timeout: 10000 })).toBeInTheDocument()
    const last = api.calls.filter((c) => c.path === '/api/v1/timeline').at(-1)!
    expect(new Date(last.query.get('start')!).getTime()).toBeLessThanOrEqual(new Date(oldYear, 0, 1).getTime())
  })

  it('opens the entity URL on double click', { timeout: 30000 }, async () => {
    installFakeApi({
      'GET /api/v1/timeline': rangeHandler(recent),
      'GET /api/v1/timeline/overview': () => overview,
      'GET /api/v1/documents/d1': () => new Response(JSON.stringify({ detail: { code: 'not_found', message: 'x' } }), { status: 404 }),
    })
    const { router } = renderApp('/timeline')
    fireEvent.doubleClick(await screen.findByRole('button', { name: /Synthetischer Arztbrief/ }, { timeout: 15000 }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/documents/d1'))
  })
})
