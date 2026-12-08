import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import labsModule from './index'
import { MATRIX_PREFS_KEY } from './matrixPrefs'
import { catalog, cell, labValue, matrix, series } from './testData'

const handlers = {
  'GET /api/v1/labs/catalog': () => catalog,
  'GET /api/v1/labs/matrix': () => matrix,
  'GET /api/v1/labs/stats': () => ({ reports: 2, values: 3, unverified: 1, codes: 2, firstDate: '2025-09-01', lastDate: '2026-03-12' }),
  'GET /api/v1/labs/values': () => ({ items: [labValue('u1')], total: 1 }),
  'GET /api/v1/labs/values/v1': () => labValue('v1', { valueNum: 16.8, verifiedAt: '2026-03-13T10:00:00Z', rawValue: '16,8', out: 'H' }),
  'POST /api/v1/labs/values/verify': () => ({ verified: 1 }),
}

const CAPTION = 'Laborwerte nach Parameter und Abnahmedatum'
const findMatrix = () => screen.findByRole('table', { name: CAPTION }, { timeout: 15000 })
const storedPrefs = () => JSON.parse(localStorage.getItem(MATRIX_PREFS_KEY) ?? '{}') as Record<string, unknown>
const groupToggle = (table: HTMLElement, name: string) => within(table).getByRole('button', { name: new RegExp(`^${name}`) })

describe('labs module', () => {
  it('declares every contract', () => {
    expect(labsModule.id).toBe('labs')
    expect(labsModule.routes?.map((r) => r.path)).toEqual([
      'labs',
      'labs/compare',
      'labs/import',
      'labs/new',
      'labs/derived/:markerId',
      'labs/:code',
    ])
    expect(labsModule.captureReviewers?.[0].kind).toBe('labs.lab_report')
    expect(labsModule.dashboardWidgets?.[0].id).toBe('labs-latest')
    expect(labsModule.settingsPanels?.[0].id).toBe('labs')
    expect(labsModule.nav?.[0].group).toBe('measurements')
  })

  it('renders a dense matrix that marks only out-of-range values, plus unverified panel and Thea context', { timeout: 30000 }, async () => {
    const api = installFakeApi(handlers)
    const { container } = renderApp('/labs')
    const table = await findMatrix()
    expect(table).toHaveAttribute('data-density', 'compact')
    const [corner, newest, older] = within(table).getAllByRole('columnheader')
    expect(corner).toHaveTextContent('Parameter')
    // compact date headers, full date and lab in the tooltip
    expect(newest).toHaveTextContent('12.03.26')
    expect(newest).toHaveAttribute('title', '12.03.2026 · Neueste Abnahme · Synthetisches Labor')
    expect(older).toHaveTextContent('01.09.25')
    expect(within(table).queryByText('Synthetisches Labor')).toBeNull()

    // one line per parameter: name + unit suffix, the reference is not repeated in the label
    const hb = within(table).getByRole('button', { name: 'Hämoglobin' }).closest('tr')!
    expect(within(hb).getByText('g/dL', { selector: '.lab-unit' })).toBeInTheDocument()
    expect(within(hb).queryByText('12,0–16,0 g/dL')).toBeNull()
    expect(within(hb).getByRole('rowheader')).toHaveTextContent('Laborreferenz 12,0–16,0 g/dL') // screen readers only
    expect(container.querySelector('.lab-row-ref')).toBeNull()

    const [newHb, oldHb] = within(hb).getAllByRole('cell')
    expect(newHb).toHaveClass('lab-out')
    expect(within(newHb).getByText('↑')).toHaveAttribute('aria-hidden', 'true')
    expect(within(newHb).getByText('Darüber').closest('.sr-only')).toBeInTheDocument()
    expect(newHb).toHaveAttribute('title', '16,8 · Darüber · Referenz 12,0–16,0 g/dL · Synthetisches Labor')
    expect(oldHb).not.toHaveClass('lab-out')
    expect(oldHb.querySelector('.lab-mark')).toBeNull()
    expect(within(oldHb).getByText('Im Bereich').closest('.sr-only')).toBeInTheDocument()
    const low = within(table).getByText('<70').closest('td')!
    expect(low).toHaveClass('lab-out')
    expect(within(low).getByText('↓')).toBeInTheDocument()
    // never the red theme classes for health values
    expect(container.querySelector('.is-out, .flag')).toBeNull()

    // group headers: name, parameter count, flagged values in the newest column
    const blood = groupToggle(table, 'Blutbild')
    expect(blood).toHaveTextContent('1 auffällig')
    expect(blood).toHaveAccessibleName(/1 Wert außerhalb des Referenzbereichs in der neuesten Abnahme \(12\.03\.2026\)/)
    expect(groupToggle(table, 'Zuckerstoffwechsel')).toHaveTextContent('1 auffällig')
    expect(groupToggle(table, 'Berechnete Marker')).not.toHaveTextContent('auffällig')

    // unverified values are listed separately and can be confirmed
    const pending = await screen.findByRole('region', { name: 'Unbestätigt' })
    const expandPending = within(pending).getByRole('button', { name: '1 unbestätigter Laborwert' })
    expect(expandPending).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(expandPending)
    fireEvent.click(within(pending).getByRole('button', { name: 'Alle bestätigen' }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/labs/values/verify')
      expect(call?.body).toEqual({ ids: ['u1'] })
    })

    await waitFor(
      () => {
        const call = api.calls.find(
          (c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string; screen: string }).module === 'labs',
        )
        expect(call).toBeTruthy()
        const body = call!.body as { screen: string; entities: Array<{ type: string; id: string }> }
        expect(body.screen).toBe('matrix')
        expect(body.entities).toContainEqual(expect.objectContaining({ type: 'observation_code', id: 'hb' }))
        expect(body.entities).toContainEqual(expect.objectContaining({ type: 'lab_marker', id: 'tg_hdl_ratio' }))
      },
      { timeout: 10000 },
    )
  })

  it('keeps changing references and missing ranges with the corresponding measurement', async () => {
    installFakeApi({
      ...handlers,
      'GET /api/v1/labs/matrix': () => ({ ...matrix, rows: [{
        ...matrix.rows[0],
        cells: [
          cell(matrix.dates[0].date, 15, { refLow: null, refHigh: 16, refText: 'bis 16', refComparator: '<=', comparator: '>', referenceStatus: 'unknown' }),
          cell(matrix.dates[1].date, 15, { refLow: null, refHigh: null, refText: null, referenceStatus: 'no_reference' }),
        ],
      }] }),
    })
    renderApp('/labs')
    const table = await findMatrix()
    const row = within(table).getByRole('button', { name: 'Hämoglobin' }).closest('tr')!
    const cells = within(row).getAllByRole('cell')
    expect(cells[0]).toHaveTextContent('Ohne Referenz')
    expect(cells[1]).toHaveTextContent('Nicht eindeutig')
    expect(cells[1]).toHaveTextContent('Referenz ≤ 16,0 g/dL')
    expect(within(row).queryByText('Im Bereich')).toBeNull()

    fireEvent.click(screen.getByRole('checkbox', { name: 'Referenzspalte' }))
    expect(within(row).getAllByRole('cell')[0]).toHaveTextContent('Je nach Befund')
  })

  it('collapses groups, remembers them per browser and expands or collapses all', { timeout: 30000 }, async () => {
    installFakeApi(handlers)
    const first = renderApp('/labs')
    let table = await findMatrix()
    const category = groupToggle(table, 'Blutbild')
    expect(category).toHaveAttribute('aria-expanded', 'true')

    fireEvent.click(category)
    expect(category).toHaveAttribute('aria-expanded', 'false')
    expect(within(table).queryByRole('button', { name: 'Hämoglobin' })).toBeNull()
    expect(within(table).getByRole('button', { name: 'Glukose' })).toBeInTheDocument()
    expect(storedPrefs().collapsed).toEqual(['blutbild'])

    // a new visit in the same browser starts with the group collapsed
    first.unmount()
    renderApp('/labs')
    table = await findMatrix()
    expect(groupToggle(table, 'Blutbild')).toHaveAttribute('aria-expanded', 'false')
    expect(within(table).queryByRole('button', { name: 'Hämoglobin' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Alle aufklappen' }))
    expect(groupToggle(table, 'Blutbild')).toHaveAttribute('aria-expanded', 'true')
    expect(within(table).getByRole('button', { name: 'Hämoglobin' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Alle aufklappen' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'Alle zuklappen' }))
    for (const name of ['Blutbild', 'Zuckerstoffwechsel', 'Berechnete Marker']) {
      expect(groupToggle(table, name)).toHaveAttribute('aria-expanded', 'false')
    }
    expect(within(table).queryByRole('button', { name: 'Glukose' })).toBeNull()
    expect(storedPrefs().collapsed).toEqual(expect.arrayContaining(['blutbild', 'glukose', 'derived']))
  })

  it('shows only flagged measurements with the prominent toggle', async () => {
    installFakeApi(handlers)
    renderApp('/labs')
    const table = await findMatrix()
    const toggle = screen.getByRole('button', { name: /^Nur auffällige/ })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(toggle).toHaveTextContent('2') // Hämoglobin and Glukose have flagged values

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(within(table).getByText('16,8')).toBeInTheDocument()
    expect(within(table).queryByText('13,4')).toBeNull()
    expect(within(table).queryByText('01.09.25')).toBeNull()
    expect(within(table).queryByText('Berechnete Marker')).toBeNull()
    expect(storedPrefs().onlyAbnormal).toBe(true)

    fireEvent.click(toggle)
    expect(within(table).getByText('13,4')).toBeInTheDocument()
    expect(within(table).getByText('01.09.25')).toBeInTheDocument()
  })

  it('filters parameters by name, group label and without diacritics', async () => {
    installFakeApi(handlers)
    renderApp('/labs')
    let table = await findMatrix()
    fireEvent.click(groupToggle(table, 'Blutbild')) // collapsed groups open while filtering
    const search = screen.getByRole('searchbox', { name: 'Parameter filtern' })

    fireEvent.change(search, { target: { value: 'hamoglobin' } })
    expect(within(table).getByRole('button', { name: 'Hämoglobin' })).toBeInTheDocument()
    expect(within(table).queryByRole('button', { name: 'Glukose' })).toBeNull()
    expect(within(table).queryByText('Berechnete Marker')).toBeNull()
    expect(groupToggle(table, 'Blutbild')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Alle zuklappen' })).toBeDisabled()

    fireEvent.change(search, { target: { value: 'zucker' } })
    expect(within(table).getByRole('button', { name: 'Glukose' })).toBeInTheDocument()
    expect(within(table).queryByRole('button', { name: 'Hämoglobin' })).toBeNull()

    fireEvent.change(search, { target: { value: 'xyz' } })
    expect(await screen.findByText('Kein Parameter passt zu „xyz“')).toBeInTheDocument()
    expect(screen.queryByRole('table', { name: CAPTION })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Filter leeren' }))
    table = await findMatrix()
    expect(search).toHaveValue('')
    expect(groupToggle(table, 'Blutbild')).toHaveAttribute('aria-expanded', 'false')
  })

  it('puts values without catalog code into a final group', async () => {
    const unmapped = {
      key: 'raw:synthetischer rohwert', kind: 'unmapped' as const, code: null, name: 'Synthetischer Rohwert',
      names: { de: 'Synthetischer Rohwert', en: 'Synthetischer Rohwert' }, panel: 'unmapped', unit: 'U/L', decimals: null, sortOrder: 100000,
      cells: [cell('2026-03-12', 3, { observationId: 'x1', unit: 'U/L', refLow: 1, refHigh: 5, refText: '1-5' })],
    }
    const [hb, glucose, derived] = matrix.rows
    installFakeApi({
      ...handlers,
      'GET /api/v1/labs/matrix': () => ({ ...matrix, rows: [hb, unmapped, glucose, derived], panels: [...matrix.panels, { id: 'unmapped', order: 22, count: 1 }] }),
    })
    const { container } = renderApp('/labs')
    const table = await findMatrix()
    const panels = [...container.querySelectorAll('tbody[data-panel]')].map((group) => group.getAttribute('data-panel'))
    expect(panels).toEqual(['blutbild', 'glukose', 'derived', 'unmapped'])
    const group = container.querySelector('tbody[data-panel="unmapped"]') as HTMLElement
    expect(within(group).getByRole('button', { name: /^Weitere \(nicht zugeordnet\)/ })).toBeInTheDocument()
    expect(within(group).getByRole('rowheader', { name: /^Synthetischer Rohwert/ })).toHaveTextContent('U/L')
    expect(within(table).queryByRole('button', { name: 'Synthetischer Rohwert' })).toBeNull() // no trend without a code
  })

  it('switches density and the reference column and remembers both', { timeout: 30000 }, async () => {
    installFakeApi(handlers)
    const first = renderApp('/labs')
    let table = await findMatrix()
    expect(within(table).queryByRole('columnheader', { name: 'Ref.' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Komfort' }))
    expect(table).toHaveAttribute('data-density', 'comfort')
    expect(within(table).getAllByText('Synthetisches Labor').length).toBeGreaterThan(0) // lab under the date
    fireEvent.click(screen.getByRole('checkbox', { name: 'Referenzspalte' }))
    expect(within(table).getByRole('columnheader', { name: 'Ref.' })).toBeInTheDocument()
    const hb = within(table).getByRole('button', { name: 'Hämoglobin' }).closest('tr')!
    expect(within(hb).getAllByRole('cell')[0]).toHaveTextContent('12,0–16,0')
    expect(storedPrefs()).toMatchObject({ density: 'comfort', showRef: true })

    first.unmount()
    renderApp('/labs')
    table = await findMatrix()
    expect(table).toHaveAttribute('data-density', 'comfort')
    expect(within(table).getByRole('columnheader', { name: 'Ref.' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Komfort' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('ignores broken stored preferences', async () => {
    localStorage.setItem(MATRIX_PREFS_KEY, '{"collapsed": "blutbild", "density": "huge", "onlyAbnormal": 1}')
    installFakeApi(handlers)
    renderApp('/labs')
    const table = await findMatrix()
    expect(table).toHaveAttribute('data-density', 'compact')
    expect(groupToggle(table, 'Blutbild')).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: /^Nur auffällige/ })).toHaveAttribute('aria-pressed', 'false')
  })

  it('shows details of a clicked cell and filters by panel', { timeout: 30000 }, async () => {
    installFakeApi(handlers)
    renderApp('/labs')
    const table = await findMatrix()
    const mark = within(table).getByText('↑', { selector: '.lab-mark' })
    fireEvent.click(mark.closest('td')!)
    expect(await screen.findByText('Wie im Befund', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(await screen.findByText('16,8 g/dl')).toBeInTheDocument()
    expect(screen.getAllByText('über dem Referenzbereich des Labors').length).toBeGreaterThan(0)

    fireEvent.change(screen.getByRole('combobox', { name: 'Gruppen' }), { target: { value: 'glukose' } })
    await waitFor(() => expect(within(table).queryByRole('button', { name: 'Hämoglobin' })).toBeNull())
    expect(within(table).getByRole('button', { name: 'Glukose' })).toBeInTheDocument()
  })

  it('restores matrix filters, report highlight and scroll when returning from a trend', async () => {
    installFakeApi({ ...handlers, 'GET /api/v1/labs/series': () => series })
    const { router } = renderApp('/labs?report=r1')
    await findMatrix()
    fireEvent.click(screen.getByRole('button', { name: '5 Jahre' }))
    fireEvent.click(screen.getByRole('button', { name: 'SI' }))
    let table = await findMatrix()
    fireEvent.change(screen.getByRole('combobox', { name: 'Gruppen' }), { target: { value: 'glukose' } })
    fireEvent.click(screen.getByRole('button', { name: /^Nur auffällige/ }))
    fireEvent.change(screen.getByRole('searchbox', { name: 'Parameter filtern' }), { target: { value: 'glu' } })

    let viewport = table.closest('.lab-matrix-wrap')!
    viewport.scrollLeft = 125
    viewport.scrollTop = 90
    fireEvent.click(within(table).getByRole('button', { name: 'Glukose' }))
    await screen.findByRole('heading', { name: 'Glukose', level: 1 })
    await act(async () => { await router.navigate(-1) })

    table = await findMatrix()
    viewport = table.closest('.lab-matrix-wrap')!
    await waitFor(() => expect([viewport.scrollLeft, viewport.scrollTop]).toEqual([125, 90]))
    expect(screen.getByRole('combobox', { name: 'Gruppen' })).toHaveValue('glukose')
    expect(screen.getByRole('button', { name: 'SI' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '5 Jahre' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /^Nur auffällige/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('searchbox', { name: 'Parameter filtern' })).toHaveValue('glu')
    expect(router.state.location.search).toBe('?report=r1')

    fireEvent.click(within(table).getByText('<70').closest('td')!)
    const trendLink = await screen.findByRole('link', { name: 'Verlauf öffnen' })
    expect(trendLink).toHaveAttribute('href', '/labs/glucose')
    fireEvent.click(trendLink)
    const trend = await screen.findByRole('table', { name: 'Werte Glukose' })
    fireEvent.click(within(trend).getByText('01.02.2024'))
    expect(router.state.location.search).toBe('?observation=s1')
    const section = screen.getByRole('navigation', { name: 'Labor' })
    fireEvent.click(within(section).getByRole('link', { name: 'Übersicht' }))
    table = await findMatrix()
    viewport = table.closest('.lab-matrix-wrap')!
    await waitFor(() => expect([viewport.scrollLeft, viewport.scrollTop]).toEqual([125, 90]))
    expect(screen.getByRole('combobox', { name: 'Gruppen' })).toHaveValue('glukose')
    expect(router.state.location.search).toBe('?report=r1')
  })

  it('carries the selected measurement into recommendations opened from the sidebar', async () => {
    installFakeApi(handlers)
    const { router } = renderApp('/labs')
    const table = await findMatrix()
    fireEvent.click(within(table).getByText('16,8').closest('td')!)
    const section = screen.getByRole('navigation', { name: 'Labor' })
    fireEvent.click(within(section).getByRole('link', { name: 'Empfehlungen' }))
    await screen.findByRole('heading', { name: 'Empfehlungen', level: 1 })
    expect(router.state.location.search).toBe('?tab=recommendations&observation=v1')
    expect(within(section).getByRole('link', { name: 'Empfehlungen' })).toHaveAttribute('aria-current', 'page')
  })

  it('shows an empty state with one action', { timeout: 30000 }, async () => {
    installFakeApi({
      ...handlers,
      'GET /api/v1/labs/matrix': () => ({ ...matrix, rows: [], dates: [], panels: [], unverifiedCount: 0, totalValues: 0 }),
      'GET /api/v1/labs/values': () => ({ items: [], total: 0 }),
    })
    renderApp('/labs')
    expect(await screen.findByText('Noch keine Laborwerte', {}, { timeout: 15000 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ersten Befund eingeben' })).toHaveAttribute('href', '/labs/new')
  })
})
