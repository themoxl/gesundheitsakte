import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { BodyFilter, useBodyFilter } from './BodyFilter'
import { makeOverview } from './figure/overview.fixture'

/** A list page in miniature: three invented records, the filter in its toolbar. */
function ListPage() {
  const body = useBodyFilter('condition', 'p1')
  const rows = ['c1', 'c2', 'c3'].filter((id) => body.matches(id))
  return (
    <div className="page-body">
      <div className="toolbar">
        <BodyFilter filter={body} />
      </div>
      <ul aria-label="Liste">
        {rows.map((id) => (
          <li key={id}>{id}</li>
        ))}
      </ul>
      {rows.length === 0 && body.empty}
    </div>
  )
}

function install(ids: (query: URLSearchParams) => string[] = () => ['c2']) {
  const api = installFakeApi({
    'GET /api/v1/body/overview': () => makeOverview({ knee: [0, 2], brain: 1, liver: 1, lower_limb: [1, 0] }),
    'GET /api/v1/body/refs': ({ query }) => ({ ids: ids(query) }),
  })
  const requests = (path: string) => api.calls.filter((call) => call.path === path).map((call) => Object.fromEntries(call.query))
  return { api, requests }
}
const render = (path = '/list') => renderApp(path, [{ path: 'list', element: <ListPage /> }])
const rows = () => within(screen.getByRole('list', { name: 'Liste' })).queryAllByRole('listitem').map((row) => row.textContent)
const address = (router: { state: { location: { pathname: string; search: string } } }) => router.state.location.pathname + router.state.location.search
const filter = () => within(screen.getByRole('group', { name: 'Nach Körperteil filtern' }))

describe('body filter for the lists of a module', () => {
  it('asks the server nothing until it is used, then shows the figure marked for this kind of record', async () => {
    const { requests } = install()
    render()
    const button = await screen.findByRole('button', { name: 'Körper' })
    expect(rows()).toEqual(['c1', 'c2', 'c3'])
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(requests('/api/v1/body/overview')).toEqual([])
    expect(requests('/api/v1/body/refs')).toEqual([])

    fireEvent.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    const popover = within(screen.getByRole('dialog', { name: 'Nach Körperteil filtern' }))
    const front = within(await popover.findByRole('group', { name: 'Körper von vorne' }))
    expect(popover.getByRole('group', { name: 'Körper von hinten' })).toBeInTheDocument()
    expect(requests('/api/v1/body/overview')).toEqual([{ person_id: 'p1', ref_type: 'condition' }])
    // Marked where this list has entries, hatched for an entry about the whole region.
    expect(front.getByRole('button', { name: 'Knie rechts, 2 Einträge' })).toHaveAttribute('data-mark', 'direct')
    expect(front.getByRole('button', { name: /^Knie links, keine Einträge/ })).toHaveAttribute('data-mark', 'region')
    expect(front.getByRole('button', { name: 'Brustkorb, keine Einträge' })).toHaveAttribute('data-mark', 'none')
    // Areas the figure does not draw as parts of their own are offered below it, with their counts.
    const parts = within(popover.getByRole('group', { name: 'Organe und weitere Bereiche' }))
    expect(parts.getAllByRole('button').map((part) => part.textContent)).toEqual(['Gehirn11 Eintrag', 'Leber11 Eintrag', 'Beine & Füße33 Einträge'])
  })

  it('narrows the list to a body part, keeps the filter in the address and removes it again', async () => {
    const { requests } = install()
    const { router } = render('/list?new=1')
    fireEvent.click(await screen.findByRole('button', { name: 'Körper' }))
    const dialog = screen.getByRole('dialog', { name: 'Nach Körperteil filtern' })
    await within(dialog).findByRole('group', { name: 'Körper von vorne' })
    fireEvent.click(dialog.querySelector('[data-zone="front.outer.knee:right"]')!)

    // Choosing closes the popover; the chip names the filter.
    expect(screen.queryByRole('dialog', { name: 'Nach Körperteil filtern' })).not.toBeInTheDocument()
    expect(address(router)).toBe('/list?new=1&body=knee&side=right')
    expect(filter().getByText('Knie · rechts')).toBeVisible()
    await waitFor(() => expect(rows()).toEqual(['c2']))
    expect(requests('/api/v1/body/refs')).toEqual([{ person_id: 'p1', ref_type: 'condition', body_area: 'knee', body_side: 'right' }])
    expect(filter().queryByRole('status')).not.toBeInTheDocument()

    // The figure shows what is chosen, from the front and from behind; choosing it again removes the filter.
    fireEvent.click(screen.getByRole('button', { name: 'Körper' }))
    const again = screen.getByRole('dialog', { name: 'Nach Körperteil filtern' })
    expect(within(again).getAllByRole('button', { pressed: true }).map((zone) => zone.getAttribute('aria-label'))).toEqual(['Knie rechts, 2 Einträge', 'Knie rechts, 2 Einträge'])
    fireEvent.click(again.querySelector('[data-zone="back.outer.knee:right"]')!)
    expect(address(router)).toBe('/list?new=1')
    expect(rows()).toEqual(['c1', 'c2', 'c3'])

    // A part of the figure stands for everything in it: the head with brain, eyes, ears …
    fireEvent.click(screen.getByRole('button', { name: 'Körper' }))
    fireEvent.click(screen.getByRole('dialog', { name: 'Nach Körperteil filtern' }).querySelector('[data-zone="front.outer.head"]')!)
    expect(address(router)).toBe('/list?new=1&body=head')
    expect(filter().getByText('Kopf')).toBeVisible()
    await waitFor(() => expect(requests('/api/v1/body/refs').at(-1)).toEqual({ person_id: 'p1', ref_type: 'condition', body_area: 'head,brain,eye,ear,nose_sinuses,mouth_teeth' }))

    // The chip removes the filter and leaves the rest of the address alone.
    fireEvent.click(filter().getByRole('button', { name: 'Körperfilter Kopf entfernen' }))
    expect(address(router)).toBe('/list?new=1')
    expect(rows()).toEqual(['c1', 'c2', 'c3'])
    expect(filter().queryByText('Kopf')).not.toBeInTheDocument()
  })

  it('filters by an organ from the list below the figure', async () => {
    const { requests } = install(() => ['c1', 'c3'])
    const { router } = render()
    fireEvent.click(await screen.findByRole('button', { name: 'Körper' }))
    const popover = within(screen.getByRole('dialog', { name: 'Nach Körperteil filtern' }))
    fireEvent.click(await popover.findByRole('button', { name: /^Leber/ }))
    expect(address(router)).toBe('/list?body=liver')
    expect(filter().getByText('Leber')).toBeVisible()
    await waitFor(() => expect(rows()).toEqual(['c1', 'c3']))
    expect(requests('/api/v1/body/refs')).toEqual([{ person_id: 'p1', ref_type: 'condition', body_area: 'liver' }])

    // In the figure the part that holds the organ is the one shown as chosen.
    fireEvent.click(screen.getByRole('button', { name: 'Körper' }))
    const again = within(screen.getByRole('dialog', { name: 'Nach Körperteil filtern' }))
    expect(again.getByRole('button', { name: /^Leber/ })).toHaveAttribute('aria-pressed', 'true')
    expect(within(again.getByRole('group', { name: 'Körper von vorne' })).getAllByRole('button', { pressed: true }).map((zone) => zone.getAttribute('aria-label'))).toEqual(['Bauch, 1 Eintrag'])
  })

  it('opens as a dialog with one large view and a front/back switch on a touch screen', async () => {
    vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({ matches: query.includes('coarse'), media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList)
    install()
    const { router } = render()
    fireEvent.click(await screen.findByRole('button', { name: 'Körper' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nach Körperteil filtern' }))
    expect(await dialog.findByRole('group', { name: 'Körper von vorne' })).toBeInTheDocument()
    expect(dialog.queryByRole('group', { name: 'Körper von hinten' })).not.toBeInTheDocument()
    expect(dialog.getByRole('button', { name: 'Vorne' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(dialog.getByRole('button', { name: 'Hinten' }))
    const back = dialog.getByRole('group', { name: 'Körper von hinten' })
    expect(dialog.queryByRole('group', { name: 'Körper von vorne' })).not.toBeInTheDocument()
    fireEvent.click(back.parentElement!.querySelector('[data-zone="back.outer.knee:right"]')!)
    expect(screen.queryByRole('dialog', { name: 'Nach Körperteil filtern' })).not.toBeInTheDocument()
    expect(address(router)).toBe('/list?body=knee&side=right')
    await waitFor(() => expect(rows()).toEqual(['c2']))
  })

  it('restores the filter from the address and says when it leaves nothing, with a way out', async () => {
    install(() => [])
    const { router } = render('/list?body=knee&side=left')
    expect(await screen.findByText('Keine Einträge zu Knie · links in dieser Liste')).toBeVisible()
    expect(rows()).toEqual([])
    expect(filter().getByText('Knie · links')).toBeVisible()
    // The way out is in the empty state itself.
    const empty = screen.getByText('Keine Einträge zu Knie · links in dieser Liste').closest('.empty') as HTMLElement
    fireEvent.click(within(empty).getByRole('button', { name: 'Körperfilter entfernen' }))
    expect(address(router)).toBe('/list')
    expect(rows()).toEqual(['c1', 'c2', 'c3'])
  })

  it('filters nothing away for an area the catalogue does not know', async () => {
    const { requests } = install()
    render('/list?body=nonsense')
    expect(await screen.findByText('nonsense')).toBeVisible()
    await waitFor(() => expect(requests('/api/v1/body/overview')).toHaveLength(1))
    await waitFor(() => expect(filter().queryByRole('status')).not.toBeInTheDocument())
    expect(rows()).toEqual(['c1', 'c2', 'c3'])
    expect(requests('/api/v1/body/refs')).toEqual([])
  })
})
