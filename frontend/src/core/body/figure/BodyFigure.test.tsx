import { fireEvent, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { makeOverview } from './overview.fixture'

function renderFigure(entries: Parameters<typeof makeOverview>[0], path = '/body') {
  installFakeApi({ 'GET /api/v1/body/overview': () => makeOverview(entries) })
  const { container, router } = renderApp(path)
  const tap = (zone: string) => fireEvent.click(container.querySelector(`[data-zone="${zone}"]`)!)
  return { container, router, tap }
}

describe('body figure', () => {
  it('names every zone with its count and shows a selected joint in both views', async () => {
    const { tap, router } = renderFigure({ knee: [0, 2], lower_limb: [0, 1], whole_body: 1 })
    const front = within(await screen.findByRole('group', { name: 'Körper von vorne' }))
    const back = within(screen.getByRole('group', { name: 'Körper von hinten' }))
    const knee = front.getByRole('button', { name: 'Knie rechts, 2 Einträge' })
    expect(knee).toHaveAttribute('aria-pressed', 'false')
    expect(knee).toHaveAttribute('data-mark', 'direct')
    expect(front.getByRole('button', { name: 'Knie links, keine Einträge' })).toHaveAttribute('data-mark', 'none')
    expect(front.getByRole('button', { name: 'Füße rechts, keine Einträge, 1 Eintrag betrifft Bein & Fuß insgesamt' })).toHaveAttribute('data-mark', 'region')
    expect(screen.getByText('Tippe auf ein Körperteil, um zu sehen, was die Akte dazu enthält.')).toBeVisible()

    tap('front.outer.knee:right')
    expect(knee).toHaveAttribute('aria-pressed', 'true')
    // The same knee is shown as selected from behind, the other knee is not.
    expect(back.getByRole('button', { name: 'Knie rechts, 2 Einträge' })).toHaveAttribute('aria-pressed', 'true')
    expect(back.getByRole('button', { name: 'Knie links, keine Einträge' })).toHaveAttribute('aria-pressed', 'false')
    expect(router.state.location.pathname + router.state.location.search).toBe('/body?area=knee&side=right')
    expect(within(screen.getByRole('complementary', { name: 'Auswahl' })).getByRole('heading', { name: 'Knie · rechts' })).toBeVisible()

    fireEvent.keyDown(knee, { key: 'Escape' })
    expect(knee).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByRole('heading', { name: 'Knie · rechts' })).not.toBeInTheDocument()
    expect(router.state.location.search).toBe('')

    // Tapping the knee from behind selects the same body part; tapping it in the front view again clears it.
    tap('back.outer.knee:right')
    expect(knee).toHaveAttribute('aria-pressed', 'true')
    tap('front.outer.knee:right')
    expect(knee).toHaveAttribute('aria-pressed', 'false')
  })

  it('selects with the keyboard, moves with the arrow keys and keeps one tab stop per view', async () => {
    renderFigure({})
    const front = within(await screen.findByRole('group', { name: 'Körper von vorne' }))
    const zones = front.getAllByRole('button')
    expect(zones.filter((zone) => zone.getAttribute('tabindex') === '0')).toHaveLength(1)
    const head = front.getByRole('button', { name: 'Kopf, keine Einträge' })
    expect(head).toHaveAttribute('tabindex', '0')

    head.focus()
    fireEvent.keyDown(head, { key: 'ArrowDown' })
    const rightEar = front.getByRole('button', { name: 'Ohr rechts, keine Einträge' })
    expect(rightEar).toHaveFocus()
    // Left and right move on screen: in the front view the right ear of the person is on the left.
    fireEvent.keyDown(rightEar, { key: 'ArrowRight' })
    expect(front.getByRole('button', { name: 'Ohr links, keine Einträge' })).toHaveFocus()
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowLeft' })
    expect(rightEar).toHaveFocus()
    fireEvent.keyDown(rightEar, { key: 'Enter' })
    expect(rightEar).toHaveAttribute('aria-pressed', 'true')
    expect(rightEar).toHaveAttribute('tabindex', '0')
    const panel = within(screen.getByRole('complementary', { name: 'Auswahl' }))
    expect(panel.getByRole('heading', { name: 'Ohr · rechts' })).toBeVisible()

    fireEvent.click(panel.getByRole('button', { name: 'Auswahl aufheben' }))
    expect(rightEar).toHaveAttribute('aria-pressed', 'false')
  })

  it('shows organs in a second layer and the spine with the kidneys from behind', async () => {
    const { tap, router } = renderFigure({ heart: 3, kidney: [0, 1], lumbar_spine: 1 })
    await screen.findByRole('group', { name: 'Körper von vorne' })
    fireEvent.click(screen.getByRole('button', { name: 'Organe' }))
    const front = within(screen.getByRole('group', { name: 'Körper von vorne' }))
    const back = within(screen.getByRole('group', { name: 'Körper von hinten' }))
    expect(front.getByRole('button', { name: 'Herz, 3 Einträge' })).toHaveAttribute('data-mark', 'direct')
    expect(front.getByRole('button', { name: 'Leber, keine Einträge' })).toBeInTheDocument()
    expect(front.getByRole('button', { name: 'Nieren rechts, 1 Eintrag' })).toBeInTheDocument()
    expect(back.getByRole('button', { name: 'Nieren rechts, 1 Eintrag' })).toBeInTheDocument()
    expect(back.getByRole('button', { name: 'Lendenwirbelsäule, 1 Eintrag' })).toHaveAttribute('data-mark', 'direct')
    expect(back.getAllByRole('button')).toHaveLength(6)

    tap('front.organs.kidney:right')
    expect(router.state.location.search).toBe('?layer=organs&area=kidney&side=right')
    expect(back.getByRole('button', { name: 'Nieren rechts, 1 Eintrag' })).toHaveAttribute('aria-pressed', 'true')
    // A body part belongs to its layer: changing the layer drops it.
    fireEvent.click(screen.getByRole('button', { name: 'Außen' }))
    expect(router.state.location.search).toBe('')
    expect(within(screen.getByRole('group', { name: 'Körper von vorne' })).getByRole('button', { name: 'Brustkorb, 3 Einträge' })).toBeInTheDocument()
  })

  it('draws head and neck as a plate of its own with every area of the region as a part', async () => {
    const { tap, router } = renderFigure({ mouth_teeth: 2, eye: [0, 1], ear: [1, 0], throat_larynx: 1 })
    await screen.findByRole('group', { name: 'Körper von vorne' })
    fireEvent.click(screen.getByRole('button', { name: 'Kopf & Hals' }))
    expect(router.state.location.search).toBe('?layer=head')
    expect(screen.queryByRole('group', { name: 'Körper von hinten' })).not.toBeInTheDocument()
    const plate = within(screen.getByRole('group', { name: 'Kopf und Hals von vorne' }))
    expect(plate.getAllByRole('button').map((zone) => zone.getAttribute('aria-label')).sort()).toEqual([
      'Auge links, keine Einträge',
      'Auge rechts, 1 Eintrag',
      'Gehirn, keine Einträge',
      'Hals, keine Einträge',
      'Kopf, keine Einträge',
      'Mund, Zähne & Kiefer, 2 Einträge',
      'Nase & Nebenhöhlen, keine Einträge',
      'Ohr links, 1 Eintrag',
      'Ohr rechts, keine Einträge',
      'Rachen & Kehlkopf, 1 Eintrag',
      'Schilddrüse, keine Einträge',
    ])

    tap('front.head.mouth')
    expect(router.state.location.search).toBe('?layer=head&area=mouth_teeth')
    expect(plate.getByRole('button', { name: 'Mund, Zähne & Kiefer, 2 Einträge' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('heading', { name: 'Mund, Zähne & Kiefer' })).toBeVisible()
  })
})
