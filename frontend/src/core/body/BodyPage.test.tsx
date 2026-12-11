import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { Schemas } from '@/core/api'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { TimelineEvent } from '@/core/timeline/api'
import type { BodyOverview } from './api'
import { makeOverview } from './figure/overview.fixture'

/** A synthetic record: invented counts, nobody's data. */
function record(): BodyOverview {
  return {
    ...makeOverview({ knee: [0, 5], head: 1, brain: 1, ear: [1, 0], nose_sinuses: 1, throat_larynx: 1 }),
    systems: [{ id: 'sensory', label: 'Sinnesorgane', count: 1, measurements: 0 }, { id: 'nervous', label: 'Nervensystem', count: 0, measurements: 0 }],
    unassigned: 2,
  }
}

function event(module: string, id: string, title: string, at: string, extra: Partial<TimelineEvent> = {}): TimelineEvent {
  return {
    id: `${module}:${id}`, personId: 'p1', module, kind: module, at, precision: 'date', title, tags: [], ref: null,
    color: null, end: null, icon: null, summary: null, url: null, ...extra,
  }
}

const exam = (at: string) =>
  event('documents', 'document:d1', 'HNO-Untersuchung', at, {
    kind: 'examination_report', ref: { type: 'document', id: 'd1', label: 'HNO-Untersuchung' }, url: '/documents/d1',
  })

/** What the invented record holds for the right knee, in the order the server sends it (newest first). */
const KNEE: TimelineEvent[] = [
  event('conditions', 'condition:c2', 'Kniearthrose (Demo)', '2025-11-20T12:00:00Z'),
  event('labs', 'report:l1', 'Synthetischer Laborbefund', '2025-06-02T12:00:00Z'),
  event('documents', 'document:d2', 'Synthetischer Befund Knie', '2025-01-15T12:00:00Z', {
    kind: 'examination_report', ref: { type: 'document', id: 'd2', label: 'Synthetischer Befund Knie' }, url: '/documents/d2',
  }),
  event('imaging', 'study:s1', 'MRT Knie rechts (Demo)', '2025-01-14T12:00:00Z'),
  event('conditions', 'condition:c1', 'Meniskusriss (Demo)', '2024-03-04T12:00:00Z', { summary: 'S83.2 · rechts' }),
]

const isRightKnee = (query: URLSearchParams) => query.get('body_area') === 'knee' && query.get('body_side') === 'right'

function install(entries: (query: URLSearchParams) => TimelineEvent[] = (query) => (isRightKnee(query) ? KNEE : [])) {
  const api = installFakeApi({
    'GET /api/v1/body/overview': record,
    'GET /api/v1/timeline': ({ query }) => ({ items: entries(query) }),
  })
  const requests = () => api.calls.filter((call) => call.path === '/api/v1/timeline')
  const asked = (test: (query: URLSearchParams) => boolean) => requests().some((call: FakeCall) => test(call.query))
  return { api, requests, asked }
}

const address = (router: { state: { location: { pathname: string; search: string } } }) => router.state.location.pathname + router.state.location.search
const selection = () => within(screen.getByRole('complementary', { name: 'Auswahl' }))
/** Names of the zones a plate shows as selected. */
const pressed = (plate: { queryAllByRole: (typeof screen)['queryAllByRole'] }) =>
  plate.queryAllByRole('button', { pressed: true }).map((zone) => zone.getAttribute('aria-label')).sort()

/** The index of body areas: the area navigation of the left sidebar. */
const sidebarIndex = async () => {
  const nav = await screen.findByRole('navigation', { name: 'Körperbereiche' })
  expect(document.getElementById('app-left-sidebar')).toContainElement(nav)
  return within(nav)
}

const windowWidth = window.innerWidth
/** The shell reads the width of the window where jsdom has no layout. */
function narrowWindow(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: width })
}
afterEach(() => narrowWindow(windowWidth))

describe('body view', () => {
  it('shows what the record holds for a tapped body part, grouped by kind, without leaving the page', async () => {
    const { requests } = install()
    const { container, router } = renderApp('/body')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    // Nothing selected, nothing loaded.
    expect(requests()).toHaveLength(0)

    fireEvent.click(container.querySelector('[data-zone="front.outer.knee:right"]')!)
    expect(address(router)).toBe('/body?area=knee&side=right')
    const panel = selection()
    expect(panel.getByRole('heading', { name: 'Knie · rechts' })).toBeVisible()
    const diagnoses = within(await panel.findByRole('region', { name: 'Diagnosen' }))

    // Kinds of record in a fixed order, anything else after them; newest first inside a kind.
    expect(panel.getAllByRole('region').map((group) => group.getAttribute('aria-label'))).toEqual(['Diagnosen', 'Bildgebung', 'Dokumente', 'Labor'])
    const rows = diagnoses.getAllByRole('button')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('Kniearthrose (Demo)')
    expect(rows[0]).toHaveTextContent('20.11.2025')
    expect(rows[1]).toHaveTextContent('Meniskusriss (Demo)')
    expect(rows[1]).toHaveTextContent('S83.2 · rechts')
    expect(panel.getByText('5 Einträge', { selector: 'p' })).toBeVisible()

    const request = requests().at(-1)!.query
    expect(Object.fromEntries(request)).toEqual({ person_id: 'p1', body_area: 'knee', body_side: 'right', limit: '200' })

    // The body stays; the only way out is the quiet link to the timeline.
    expect(screen.getByRole('group', { name: 'Körper von vorne' })).toBeInTheDocument()
    expect(panel.getByRole('link', { name: 'In der Zeitleiste zeigen' })).toHaveAttribute('href', '/timeline?bodyArea=knee&bodySide=right')
    expect(panel.getByRole('link', { name: /Alles in Bein & Fuß · rechts/ })).toHaveAttribute('href', '/body?area=lower_limb&side=right')
    expect(panel.getAllByRole('link').filter((link) => !link.getAttribute('href')!.startsWith('/body'))).toHaveLength(1)

    // A part without entries says so calmly.
    fireEvent.click(container.querySelector('[data-zone="front.outer.knee:left"]')!)
    expect(await selection().findByText('Keine Einträge zu Knie · links.')).toBeVisible()
    expect(address(router)).toBe('/body?area=knee&side=left')
  })

  it('says when the entries cannot be loaded', async () => {
    installFakeApi({
      'GET /api/v1/body/overview': record,
      'GET /api/v1/timeline': () => new Response(JSON.stringify({ detail: 'Not allowed' }), { status: 403, headers: { 'Content-Type': 'application/json' } }),
    })
    renderApp('/body?area=knee&side=right')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    expect(await selection().findByRole('alert')).toBeVisible()
    expect(selection().getByRole('heading', { name: 'Knie · rechts' })).toBeVisible()
  })

  it('keeps the selection in the address and restores it from there', async () => {
    const { asked } = install()
    const { container, router } = renderApp('/body?area=ear&side=left')
    const front = within(await screen.findByRole('group', { name: 'Körper von vorne' }))
    expect(pressed(front)).toEqual(['Ohr links, 1 Eintrag'])
    expect(selection().getByRole('heading', { name: 'Ohr · links' })).toBeVisible()
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'ear' && query.get('body_side') === 'left')).toBe(true))
    // At the ear the record offers to capture a hearing test (from the procedures module); the lists do not.
    expect(selection().getByRole('link', { name: 'Hörtest erfassen' })).toHaveAttribute('href', '/procedures?new=hearing')

    // A bundled part asks for all of its areas at once and offers them as chips.
    fireEvent.click(container.querySelector('[data-zone="front.outer.head"]')!)
    expect(address(router)).toBe('/body?area=head')
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'head,brain,eye,ear,nose_sinuses,mouth_teeth' && !query.has('body_side'))).toBe(true))
    const chips = () => within(selection().getByRole('navigation', { name: 'Auf einen Bereich eingrenzen' }))
    expect(chips().getAllByRole('link').map((chip) => chip.textContent)).toEqual(['Alle', 'Kopf1, 1 Eintrag', 'Gehirn1, 1 Eintrag', 'Ohren1, 1 Eintrag', 'Nase & Nebenhöhlen1, 1 Eintrag'])
    expect(chips().getByRole('link', { name: 'Alle' })).toHaveAttribute('aria-current', 'true')
    // The whole head is more than the ear: no hearing test here, only once its chip narrows to the ears.
    expect(selection().queryByRole('link', { name: 'Hörtest erfassen' })).not.toBeInTheDocument()
    // Areas the record holds nothing for are not offered: no row of zeros.
    expect(chips().queryByText('Augen')).not.toBeInTheDocument()
    expect(chips().queryByText('Mund, Zähne & Kiefer')).not.toBeInTheDocument()
    expect(selection().getByRole('link', { name: 'Kopf & Hals im Detail' })).toHaveAttribute('href', '/body?layer=head&area=head_neck')
    // The timeline shows the same entries for the bundle as a whole.
    expect(selection().getByRole('link', { name: 'In der Zeitleiste zeigen' }).getAttribute('href')).toMatch(/^\/timeline\?bodyArea=head%2C/)

    fireEvent.click(chips().getByRole('link', { name: /Ohren/ }))
    expect(address(router)).toBe('/body?area=head&only=ear')
    expect(selection().getByRole('link', { name: 'Hörtest erfassen' })).toBeVisible()
    fireEvent.click(chips().getByRole('link', { name: /Gehirn/ }))
    expect(address(router)).toBe('/body?area=head&only=brain')
    expect(chips().getByRole('link', { name: /Gehirn/ })).toHaveAttribute('aria-current', 'true')
    expect(chips().getByRole('link', { name: 'Alle' })).not.toHaveAttribute('aria-current')
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'brain')).toBe(true))
    expect(selection().getByRole('link', { name: 'In der Zeitleiste zeigen' })).toHaveAttribute('href', '/timeline?bodyArea=brain')
    expect(pressed(front)).toEqual(['Kopf, Einträge in 4 Bereichen'])

    // Back and forward walk through the selections.
    await act(() => router.navigate(-1))
    expect(address(router)).toBe('/body?area=head&only=ear')
    await act(() => router.navigate(-1))
    expect(address(router)).toBe('/body?area=head')
    expect(chips().getByRole('link', { name: 'Alle' })).toHaveAttribute('aria-current', 'true')
    await act(() => router.navigate(-1))
    expect(address(router)).toBe('/body?area=ear&side=left')
    expect(pressed(front)).toEqual(['Ohr links, 1 Eintrag'])
    expect(selection().getByRole('heading', { name: 'Ohr · links' })).toBeVisible()
  })

  it('selects in place from the index in the left sidebar: an area, an organ system and the entries without a body part', async () => {
    const { asked } = install((query) => (query.get('body_area') === 'knee' ? KNEE : []))
    const { router } = renderApp('/body')
    const index = await sidebarIndex()
    const front = within(screen.getByRole('group', { name: 'Körper von vorne' }))
    const back = within(screen.getByRole('group', { name: 'Körper von hinten' }))
    // With the index on the left there is no second list in the middle, and the sidebar starts with the index:
    // the main navigation is one step away (the shell's own "Alle Bereiche").
    expect(screen.queryByRole('button', { name: 'Alle Körperbereiche' })).not.toBeInTheDocument()
    expect(screen.getAllByRole('navigation', { name: 'Körperbereiche' })).toHaveLength(1)
    const sidebar = within(document.getElementById('app-left-sidebar')!)
    expect(sidebar.getByRole('button', { name: 'Alle Bereiche' })).toBeInTheDocument()
    expect(sidebar.queryByRole('link', { name: 'Zeitleiste' })).not.toBeInTheDocument()

    // Regions with their areas beneath them; head and neck is open from the start, the group comes first.
    const head = index.getByRole('button', { name: 'Unterbereiche von Kopf & Hals' })
    expect(head).toHaveAttribute('aria-expanded', 'true')
    const headAreas = within(document.getElementById(head.getAttribute('aria-controls')!)!).getAllByRole('link')
    expect(headAreas.map((row) => row.textContent)).toEqual([
      'HNO: Hals, Nase, Ohren3, 3 Einträge', 'Kopf1, 1 Eintrag', 'Gehirn1, 1 Eintrag', 'Augen0, 0 Einträge', 'Ohren1, 1 Eintrag',
      'Nase & Nebenhöhlen1, 1 Eintrag', 'Mund, Zähne & Kiefer0, 0 Einträge', 'Rachen & Kehlkopf1, 1 Eintrag', 'Hals0, 0 Einträge', 'Schilddrüse0, 0 Einträge',
    ])
    // A row without entries stays, marked as empty.
    expect(index.getByRole('link', { name: /^Augen/ })).toHaveAttribute('data-empty')
    expect(index.getByRole('link', { name: /^Ohren/ })).not.toHaveAttribute('data-empty')

    expect(index.getByRole('link', { name: /^Beine & Füße/ })).toHaveAttribute('href', '/body?area=lower_limb')
    const legs = index.getByRole('button', { name: 'Unterbereiche von Beine & Füße' })
    expect(legs).toHaveAttribute('aria-expanded', 'false')
    expect(index.queryByRole('link', { name: /^Knie/ })).not.toBeInTheDocument()
    fireEvent.click(legs)
    const knee = index.getByRole('link', { name: /^Knie/ })
    expect(knee).toHaveAttribute('href', '/body?area=knee')
    fireEvent.click(knee)

    // A row without a side means both knees, from the front and from behind.
    expect(address(router)).toBe('/body?area=knee')
    expect(knee).toHaveAttribute('aria-current', 'true')
    expect(pressed(front)).toEqual(['Knie links, keine Einträge', 'Knie rechts, 5 Einträge'])
    expect(pressed(back)).toEqual(['Knie links, keine Einträge', 'Knie rechts, 5 Einträge'])
    expect(selection().getByRole('heading', { name: 'Knie' })).toBeVisible()
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'knee' && !query.has('body_side'))).toBe(true))
    // The entries of the row are listed beside the figure.
    expect(within(await selection().findByRole('region', { name: 'Diagnosen' })).getAllByRole('button')).toHaveLength(2)

    // An organ system has its entries but no place on the figure.
    const system = index.getByRole('link', { name: /^Sinnesorgane/ })
    expect(system).toHaveAttribute('href', '/body?system=sensory')
    expect(index.getByRole('link', { name: /^Nervensystem/ })).toHaveAttribute('data-empty')
    fireEvent.click(system)
    expect(address(router)).toBe('/body?system=sensory')
    expect(system).toHaveAttribute('aria-current', 'true')
    expect(knee).not.toHaveAttribute('aria-current')
    expect(selection().getByRole('heading', { name: 'Sinnesorgane' })).toBeVisible()
    expect([...pressed(front), ...pressed(back)]).toEqual([])
    await waitFor(() => expect(asked((query) => query.get('body_system') === 'sensory' && !query.has('body_area'))).toBe(true))
    expect(selection().getByRole('link', { name: 'In der Zeitleiste zeigen' })).toHaveAttribute('href', '/timeline?bodySystem=sensory')

    const unassigned = index.getByRole('link', { name: /^Ohne Körperzuordnung/ })
    expect(unassigned).toHaveAttribute('href', '/body?area=unassigned')
    fireEvent.click(unassigned)
    expect(unassigned).toHaveAttribute('aria-current', 'true')
    expect(selection().getByRole('heading', { name: 'Ohne Körperzuordnung' })).toBeVisible()
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'unassigned')).toBe(true))
    expect(router.state.location.pathname).toBe('/body')
  })

  it('opens the region of the selection in the index and marks its row', async () => {
    install()
    const { container } = renderApp('/body?area=knee&side=right')
    const index = await sidebarIndex()
    expect(index.getByRole('button', { name: 'Unterbereiche von Beine & Füße' })).toHaveAttribute('aria-expanded', 'true')
    expect(index.getByRole('link', { name: /^Knie/ })).toHaveAttribute('aria-current', 'true')
    expect(index.getByRole('button', { name: 'Unterbereiche von Arme & Hände' })).toHaveAttribute('aria-expanded', 'false')

    // A tap on the figure moves the mark and opens the region it belongs to.
    fireEvent.click(container.querySelector('[data-zone="front.outer.shoulder:left"]')!)
    expect(index.getByRole('button', { name: 'Unterbereiche von Arme & Hände' })).toHaveAttribute('aria-expanded', 'true')
    expect(index.getByRole('link', { name: /^Schultern/ })).toHaveAttribute('aria-current', 'true')
    expect(index.getByRole('link', { name: /^Knie/ })).not.toHaveAttribute('aria-current')
    // A region can be closed again; a region itself can be selected.
    fireEvent.click(index.getByRole('button', { name: 'Unterbereiche von Arme & Hände' }))
    expect(index.queryByRole('link', { name: /^Schultern/ })).not.toBeInTheDocument()
    fireEvent.click(index.getByRole('link', { name: /^Brustkorb/ }))
    expect(index.getByRole('link', { name: /^Brustkorb/ })).toHaveAttribute('aria-current', 'true')
    expect(index.getByRole('button', { name: 'Unterbereiche von Brustkorb' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('keeps the index as one collapsed section on the page where the sidebar is a drawer', async () => {
    narrowWindow(390)
    const { asked } = install()
    const { router } = renderApp('/body')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    const toggle = screen.getByRole('button', { name: 'Alle Körperbereiche' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    const section = within(toggle.closest('section')!)
    expect(section.queryByRole('navigation')).not.toBeInTheDocument()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const index = within(section.getByRole('navigation', { name: 'Körperbereiche' }))
    fireEvent.click(index.getByRole('link', { name: /^Ohren/ }))
    expect(address(router)).toBe('/body?area=ear')
    expect(index.getByRole('link', { name: /^Ohren/ })).toHaveAttribute('aria-current', 'true')
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'ear')).toBe(true))

    // The drawer opens with the index too. Choosing a row there closes the drawer: the page stays the same page.
    const workspace = document.querySelector<HTMLElement>('.workspace')!
    fireEvent.click(screen.getByRole('button', { name: 'Menü' }))
    expect(workspace.dataset.drawer).toBe('left')
    const drawer = within(await within(document.getElementById('app-left-sidebar')!).findByRole('navigation', { name: 'Körperbereiche' }))
    fireEvent.click(drawer.getByRole('link', { name: /^HNO: Hals, Nase, Ohren/ }))
    expect(address(router)).toBe('/body?layer=head&area=ent')
    expect(workspace.dataset.drawer).toBe('')
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'ent')).toBe(true))
  })

  it('keeps the section on the page while the left sidebar is an icon rail, with one entry that opens the index', async () => {
    localStorage.setItem('gesundheitsakte.layout.v1', JSON.stringify({ left: 'mini' }))
    install()
    renderApp('/body')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    const workspace = document.querySelector('.workspace')!
    expect(workspace).toHaveAttribute('data-left', 'mini')
    expect(screen.getByRole('button', { name: 'Alle Körperbereiche' })).toHaveAttribute('aria-expanded', 'false')
    // The rail has no room for the names of the areas.
    const sidebar = within(document.getElementById('app-left-sidebar')!)
    expect(sidebar.queryByRole('link', { name: /^Kopf & Hals/ })).not.toBeInTheDocument()
    fireEvent.click(await sidebar.findByRole('button', { name: 'Körperbereiche zeigen' }))
    expect(workspace).toHaveAttribute('data-left', 'full')
    expect(await sidebar.findByRole('link', { name: /^Kopf & Hals/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Alle Körperbereiche' })).not.toBeInTheDocument()
  })

  it('offers the section on the page while the sidebar shows the main navigation instead of the index', async () => {
    install()
    renderApp('/body')
    await sidebarIndex()
    const sidebar = within(document.getElementById('app-left-sidebar')!)
    fireEvent.click(sidebar.getByRole('button', { name: 'Alle Bereiche' }))
    expect(sidebar.getByRole('link', { name: 'Zeitleiste' })).toBeInTheDocument()
    expect(sidebar.queryByRole('navigation', { name: 'Körperbereiche' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Alle Körperbereiche' })).toHaveAttribute('aria-expanded', 'false')
  })

  it('selects ears, nose and throat together as "HNO" and still each of them on its own', async () => {
    const { asked } = install()
    const { container, router } = renderApp('/body')
    const index = await sidebarIndex()
    // The row of the group opens the plate that draws all of its members.
    const row = index.getByRole('link', { name: /^HNO: Hals, Nase, Ohren/ })
    expect(row).toHaveAttribute('href', '/body?layer=head&area=ent')
    fireEvent.click(row)

    expect(address(router)).toBe('/body?layer=head&area=ent')
    const plate = within(await screen.findByRole('group', { name: 'Kopf und Hals von vorne' }))
    const members = ['Nase & Nebenhöhlen, 1 Eintrag', 'Ohr links, 1 Eintrag', 'Ohr rechts, keine Einträge', 'Rachen & Kehlkopf, 1 Eintrag']
    expect(pressed(plate)).toEqual(members)
    expect(selection().getByRole('heading', { name: 'HNO: Hals, Nase, Ohren' })).toBeVisible()
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'ent' && !query.has('body_side'))).toBe(true))
    const chips = within(selection().getByRole('navigation', { name: 'Auf einen Bereich eingrenzen' }))
    expect(chips.getAllByRole('link').map((chip) => chip.textContent)).toEqual(['Alle', 'Ohren1, 1 Eintrag', 'Nase & Nebenhöhlen1, 1 Eintrag', 'Rachen & Kehlkopf1, 1 Eintrag'])
    expect(selection().getByRole('link', { name: 'In der Zeitleiste zeigen' })).toHaveAttribute('href', '/timeline?bodyArea=ent')
    fireEvent.click(chips.getByRole('link', { name: /Ohren/ }))
    expect(address(router)).toBe('/body?layer=head&area=ent&only=ear')
    await waitFor(() => expect(asked((query) => query.get('body_area') === 'ear')).toBe(true))
    expect(selection().getByRole('link', { name: 'In der Zeitleiste zeigen' })).toHaveAttribute('href', '/timeline?bodyArea=ear')
    expect(pressed(plate)).toEqual(members)

    // The control on the plate carries the label of the server and switches the group on and off.
    const figure = within(screen.getByRole('region', { name: 'Körperfigur' }))
    const control = figure.getByRole('link', { name: /HNO: Hals, Nase, Ohren/ })
    expect(control).toHaveAttribute('aria-current', 'true')
    fireEvent.click(control)
    expect(address(router)).toBe('/body?layer=head')
    expect(pressed(plate)).toEqual([])
    fireEvent.click(figure.getByRole('link', { name: /HNO: Hals, Nase, Ohren/ }))
    expect(address(router)).toBe('/body?layer=head&area=ent')
    expect(pressed(plate)).toEqual(members)

    fireEvent.click(container.querySelector('[data-zone="front.head.nose"]')!)
    expect(address(router)).toBe('/body?layer=head&area=nose_sinuses')
    expect(pressed(plate)).toEqual(['Nase & Nebenhöhlen, 1 Eintrag'])
    expect(figure.getByRole('link', { name: /HNO: Hals, Nase, Ohren/ })).not.toHaveAttribute('aria-current')
    fireEvent.click(container.querySelector('[data-zone="front.head.ear:left"]')!)
    expect(address(router)).toBe('/body?layer=head&area=ear&side=left')
    expect(pressed(plate)).toEqual(['Ohr links, 1 Eintrag'])
  })

  it('opens an entry in the context sidebar with details, source and notes', async () => {
    const { api } = install()
    const { container, router } = renderApp('/body?area=knee&side=right')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    const row = await selection().findByRole('button', { name: /Synthetischer Befund Knie/ })
    expect(row).not.toHaveAttribute('aria-current')
    fireEvent.click(row)

    expect(row).toHaveAttribute('aria-current', 'true')
    const side = await screen.findByRole('complementary', { name: 'Kontext' })
    expect(within(side).getByRole('heading', { name: 'Synthetischer Befund Knie' })).toBeInTheDocument()
    expect(within(side).getByRole('tab', { name: 'Details' })).toBeInTheDocument()
    fireEvent.click(within(side).getByRole('tab', { name: 'Quelle' }))
    expect(await within(side).findByRole('img')).toHaveAttribute('src', '/api/v1/documents/d2/pages/1/thumb?width=320')
    fireEvent.click(within(side).getByRole('tab', { name: 'Notizen' }))
    await waitFor(() =>
      expect(api.calls.some((call) => call.path === '/api/v1/notes' && call.query.get('target_type') === 'document' && call.query.get('target_id') === 'd2')).toBe(true),
    )
    // Still on the body page, with the body part and its list.
    expect(address(router)).toBe('/body?area=knee&side=right')
    expect(selection().getByRole('heading', { name: 'Knie · rechts' })).toBeVisible()

    // Another entry replaces it; another body part closes it, because the entry belongs to the old list.
    const other = selection().getByRole('button', { name: /Kniearthrose \(Demo\)/ })
    fireEvent.click(other)
    expect(other).toHaveAttribute('aria-current', 'true')
    expect(row).not.toHaveAttribute('aria-current')
    fireEvent.click(within(side).getByRole('tab', { name: 'Details' }))
    expect(await within(side).findByRole('heading', { name: 'Kniearthrose (Demo)' })).toBeInTheDocument()
    fireEvent.click(container.querySelector('[data-zone="front.outer.knee:left"]')!)
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Kniearthrose (Demo)' })).not.toBeInTheDocument())
  })

  it('closes one thing per Escape: first the entry in the context sidebar, then the selection', async () => {
    install()
    const { router } = renderApp('/body?area=knee&side=right')
    const knee = within(await screen.findByRole('group', { name: 'Körper von vorne' })).getByRole('button', { name: 'Knie rechts, 5 Einträge' })
    const row = await selection().findByRole('button', { name: /Synthetischer Befund Knie/ })
    row.focus()
    fireEvent.click(row)
    const side = await screen.findByRole('complementary', { name: 'Kontext' })
    expect(await within(side).findByRole('heading', { name: 'Synthetischer Befund Knie' })).toBeInTheDocument()

    // From the row: the sidebar closes, the body part and its list stay, the row keeps the focus.
    fireEvent.keyDown(row, { key: 'Escape' })
    expect(screen.queryByRole('heading', { name: 'Synthetischer Befund Knie' })).not.toBeInTheDocument()
    expect(address(router)).toBe('/body?area=knee&side=right')
    expect(row).not.toHaveAttribute('aria-current')
    expect(row).toHaveFocus()
    expect(knee).toHaveAttribute('aria-pressed', 'true')

    // Once more: the selection goes, and the focus is on the body part it was.
    fireEvent.keyDown(row, { key: 'Escape' })
    expect(address(router)).toBe('/body')
    expect(knee).toHaveAttribute('aria-pressed', 'false')
    expect(knee).toHaveFocus()
    expect(screen.queryByRole('heading', { name: 'Knie · rechts' })).not.toBeInTheDocument()
  })

  it('closes the context sidebar with Escape from inside it and goes back to the entry', async () => {
    install()
    const { router } = renderApp('/body?area=knee&side=right')
    await screen.findByRole('group', { name: 'Körper von vorne' })
    const row = await selection().findByRole('button', { name: /Synthetischer Befund Knie/ })
    fireEvent.click(row)
    const side = await screen.findByRole('complementary', { name: 'Kontext' })
    const tab = await within(side).findByRole('tab', { name: 'Quelle' })
    tab.focus()
    fireEvent.keyDown(tab, { key: 'Escape' })
    expect(screen.queryByRole('tab', { name: 'Quelle' })).not.toBeInTheDocument()
    expect(row).toHaveFocus()
    expect(address(router)).toBe('/body?area=knee&side=right')
  })

  it('shows where lab values and vital signs belong: on the figure, in the index, in names and chips', async () => {
    const api = installFakeApi({
      'GET /api/v1/body/overview': () => ({
        ...makeOverview({ thyroid: 1 }, { liver: 5, thyroid: 2 }),
        systems: [{ id: 'blood', label: 'Blut', count: 0, measurements: 11 }, { id: 'skin', label: 'Haut', count: 0, measurements: 0 }],
      }),
      'GET /api/v1/body/measurements': () => [],
    })
    const { container, router } = renderApp('/body')
    const index = await sidebarIndex()
    // The index: values behind entries, a row with values is not an empty row, and nothing says "Leber 0".
    fireEvent.click(index.getByRole('button', { name: 'Unterbereiche von Bauch & Becken' }))
    const liver = index.getByRole('link', { name: /^Leber/ })
    expect(liver).toHaveAccessibleName('Leber, 5 Messwerte')
    expect(liver).not.toHaveAttribute('data-empty')
    expect(index.getByRole('link', { name: /^Schilddrüse/ })).toHaveAccessibleName('Schilddrüse, 1 Eintrag, 2 Messwerte')
    expect(index.getByRole('link', { name: /^Bauch & Becken/ })).toHaveAccessibleName('Bauch & Becken, 5 Messwerte')
    expect(index.getByRole('link', { name: /^Blut/ })).toHaveAccessibleName('Blut, 11 Messwerte')
    expect(index.getByRole('link', { name: /^Blut/ })).not.toHaveAttribute('data-empty')
    expect(index.getByRole('link', { name: /^Haut/ })).toHaveAttribute('data-empty')
    expect(index.getByRole('link', { name: /^Magen/ })).toHaveAttribute('data-empty')

    // The figure: the part that holds the liver is marked and named, with a ring instead of the dot.
    const front = within(screen.getByRole('group', { name: 'Körper von vorne' }))
    const abdomen = front.getByRole('button', { name: 'Bauch, keine Einträge, Messwerte vorhanden' })
    expect(abdomen).toHaveAttribute('data-measured')
    expect(abdomen).toHaveAttribute('data-mark', 'none')
    expect(front.getByRole('button', { name: 'Hals, 1 Eintrag, Messwerte vorhanden' })).toHaveAttribute('data-mark', 'direct')
    expect(front.getByRole('button', { name: 'Brustkorb, keine Einträge' })).not.toHaveAttribute('data-measured')
    expect(container.querySelectorAll('.body-fig[data-view="front"] .body-dots g[data-kind="values"]')).toHaveLength(1)
    expect(container.querySelectorAll('.body-fig[data-view="front"] .body-dots g[data-kind="both"]')).toHaveLength(1)
    expect(screen.getByText('Laborwerte oder Vitalwerte zu diesem Körperteil')).toBeVisible()

    // A bundled part offers only the areas the record holds something for; one with values can be chosen.
    fireEvent.click(container.querySelector('[data-zone="front.outer.abdomen"]')!)
    const chips = within(selection().getByRole('navigation', { name: 'Auf einen Bereich eingrenzen' }))
    expect(chips.getAllByRole('link').map((chip) => chip.textContent)).toEqual(['Alle', 'Leber5, 5 Messwerte'])
    fireEvent.click(chips.getByRole('link', { name: /^Leber/ }))
    expect(address(router)).toBe('/body?area=abdomen&only=liver')
    await waitFor(() => expect(api.calls.some((call) => call.path === '/api/v1/body/measurements' && call.query.get('body_area') === 'liver')).toBe(true))

    // In the organs layer the liver itself carries the number.
    fireEvent.click(screen.getByRole('button', { name: 'Organe' }))
    const organs = within(screen.getByRole('group', { name: 'Körper von vorne' }))
    expect(organs.getByRole('button', { name: 'Leber, keine Einträge, 5 Messwerte' })).toHaveAttribute('data-measured')
    expect(organs.getByRole('button', { name: 'Schilddrüse, 1 Eintrag, 2 Messwerte' })).toHaveAttribute('data-mark', 'direct')
  })

  it('replaces body assignments from an entry and restores automatic assignment', async () => {
    const at = new Date().toISOString()
    const derived: Schemas['BodyAssignmentsRead'] = {
      assignments: [{ area: null, side: null, system: 'nervous' }], origin: 'derived', canWrite: true,
    }
    let assigned = derived
    const api = installFakeApi({
      'GET /api/v1/body/overview': record,
      'GET /api/v1/body/assignments': () => assigned,
      'PUT /api/v1/body/assignments': ({ body }) => {
        assigned = { ...assigned, assignments: (body as typeof assigned).assignments, origin: 'manual' }
        return assigned
      },
      'DELETE /api/v1/body/assignments': () => (assigned = derived),
      'GET /api/v1/timeline/overview': () => ({
        first: at, last: at, total: 1, years: [{ year: new Date(at).getFullYear(), count: 1 }], modules: [{ module: 'documents', count: 1 }],
      }),
      'GET /api/v1/timeline': () => ({ items: [exam(at)] }),
    })
    renderApp('/timeline')
    fireEvent.click(await screen.findByRole('button', { name: /HNO-Untersuchung/ }))
    const section = within(await screen.findByRole('region', { name: 'Körperzuordnung' }))

    expect(await section.findByText('Nervensystem')).toBeVisible()
    fireEvent.click(section.getByRole('button', { name: 'Zuordnung bearbeiten' }))
    fireEvent.change(section.getByRole('combobox', { name: 'Zuordnung zu' }), { target: { value: 'area' } })
    fireEvent.change(section.getByRole('combobox', { name: 'Körperbereich' }), { target: { value: 'ear' } })
    fireEvent.change(section.getByRole('combobox', { name: 'Seite' }), { target: { value: 'left' } })
    fireEvent.click(section.getByRole('button', { name: 'Zuordnung speichern' }))

    expect(await section.findByText('Ohren · Links')).toBeVisible()
    const update = api.calls.find((call) => call.method === 'PUT' && call.path === '/api/v1/body/assignments')
    expect(update?.body).toEqual({ refType: 'document', refId: 'd1', assignments: [{ area: 'ear', side: 'left', system: null }] })

    fireEvent.click(section.getByRole('button', { name: 'Zuordnung bearbeiten' }))
    fireEvent.click(section.getByRole('button', { name: 'Automatische Zuordnung verwenden' }))
    await waitFor(() => expect(section.getByText('Nervensystem')).toBeVisible())
    expect(api.calls.some((call) => call.method === 'DELETE' && call.query.get('ref_id') === 'd1')).toBe(true)
  })
})
