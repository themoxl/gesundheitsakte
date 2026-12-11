import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { entries, makeBonus, makeStatusResponse, rules } from './fixtures'

const T = { timeout: 10000 }

describe('Zahn-Bonusheft', () => {
  it('shows years with symbols and text, streak, level and the unverified 2027 note', async () => {
    const api = installFakeApi({
      'GET /api/v1/checkups/bonus': () => makeBonus(),
      'GET /api/v1/checkups/rules': () => rules,
      'GET /api/v1/checkups/entries': () => ({
        items: [...entries.items, { ...entries.items[0], id: 'd1', ruleId: 'dental_adult', doneOn: '2023-03-01', precision: 'day' }],
        total: 3,
      }),
    })
    renderApp('/checkups/bonus')
    const cell2022 = (await screen.findByText('2022', { selector: '.chk-year-num' }, T)).closest('button')!
    expect(cell2022).toHaveAttribute('data-status', 'tolerated_gap')
    expect(within(cell2022).getByText('Lücke toleriert')).toBeInTheDocument()
    const cell2020 = screen.getByText('2020', { selector: '.chk-year-num' }).closest('button')!
    expect(within(cell2020).getByText('Ausnahme 2020')).toBeInTheDocument()
    expect(within(screen.getByText('2018', { selector: '.chk-year-num' }).closest('button')!).getByText('Lücke')).toBeInTheDocument()
    expect(within(screen.getByText('2026', { selector: '.chk-year-num' }).closest('button')!).getByText('offen')).toBeInTheDocument()

    expect(screen.getByText('70 %')).toBeInTheDocument()
    expect(screen.getByText('75 % in 3 Jahren')).toBeInTheDocument()
    expect(screen.getByText('2019–2025')).toBeInTheDocument()
    const note = screen.getByText(/Ab 01\.01\.2027 soll der Zuschuss/).closest('.note-strip')
    expect(note).toHaveClass('warning')
    expect(note).toHaveTextContent('ungeprüft')

    fireEvent.click(screen.getByText('2023', { selector: '.chk-year-num' }))
    expect(await screen.findByRole('link', { name: /01\.03\.2023/ })).toHaveAttribute('href', '/checkups?entry=d1')
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'checkup_entry' && c.query.get('target_id') === 'd1')).toBe(true))

    await waitFor(
      () =>
        expect(
          api.calls.find(
            (c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string; screen: string }).screen === 'bonus',
          ),
        ).toBeTruthy(),
      { timeout: 10000 },
    )
  })

  it('offers to record the first dental check-up when there are no years', async () => {
    installFakeApi({ 'GET /api/v1/checkups/bonus': () => makeBonus({ years: [], streakYears: 0, streakStart: null, streakEnd: null, percent: 60 }) })
    renderApp('/checkups/bonus')
    expect(await screen.findByText('Noch keine Zahnkontrolle erfasst.', {}, T)).toBeInTheDocument()
  })
})

describe('dashboard widget', () => {
  it('lists checkups due according to the catalog on the start page', async () => {
    installFakeApi({ 'GET /api/v1/checkups/status': () => makeStatusResponse() })
    renderApp('/')
    const link = await screen.findByRole('link', { name: 'Hautkrebs-Screening' }, T)
    expect(link).toHaveAttribute('href', '/checkups?rule=skin_cancer_35')
    expect(screen.queryByRole('link', { name: 'U9' })).toBeNull()
  })
})
