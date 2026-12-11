import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { entries, makeStatusResponse, rules } from './fixtures'
import checkupsModule from './index'

const T = { timeout: 10000 }

function fakeBackend(extra: Parameters<typeof installFakeApi>[0] = {}) {
  return installFakeApi({
    'GET /api/v1/checkups/rules': () => rules,
    'GET /api/v1/checkups/status': () => makeStatusResponse(),
    'GET /api/v1/checkups/entries': () => entries,
    'GET /api/v1/notes': () => ({ items: [], total: 0 }),
    ...extra,
  })
}

describe('checkups module', () => {
  it('declares nav, routes and the dashboard widget', () => {
    expect(checkupsModule.id).toBe('checkups')
    expect(checkupsModule.nav?.[0]).toMatchObject({ to: '/checkups', icon: 'stethoscope', group: 'medication', order: 30 })
    expect(checkupsModule.routes?.map((r) => r.path)).toEqual(['checkups', 'checkups/bonus'])
    expect(checkupsModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('renders the status table and entries and publishes the Thea context', async () => {
    const api = fakeBackend()
    renderApp('/checkups')
    const statusTable = (await screen.findByRole('table', { name: 'Laut Katalog' }, T)) as HTMLTableElement
    expect(within(statusTable).getByText('Hautkrebs-Screening')).toBeInTheDocument()
    expect(within(statusTable).getByText('fällig seit 01/2025')).toBeInTheDocument()
    expect(within(statusTable).getByText('ab 10.02.2027')).toBeInTheDocument()
    // "due" is a warn badge with text, never a danger badge
    const badge = within(statusTable).getByText('fällig', { selector: '.badge *, .badge' }).closest('.badge')
    expect(badge).toHaveClass('warn')
    expect(statusTable.querySelector('.badge.danger')).toBeNull()
    expect(within(statusTable).getByText('ungeprüft')).toBeInTheDocument()
    // not applicable rules and rules starting more than a year ahead are hidden until "show all"
    expect(within(statusTable).queryByText('U9')).toBeNull()
    expect(within(statusTable).queryByText('Mammographie-Screening')).toBeNull()
    fireEvent.click(screen.getByLabelText('Alle Regeln anzeigen (+2)'))
    expect(await within(statusTable).findByText('U9')).toBeInTheDocument()
    expect(within(statusTable).getByText('Mammographie-Screening')).toBeInTheDocument()

    const entriesTable = screen.getByRole('table', { name: 'Einträge' })
    expect(within(entriesTable).getByText('Augenärztliche Kontrolle')).toBeInTheDocument()
    expect(within(entriesTable).getByText('05/2023')).toBeInTheDocument()

    await waitFor(
      () => {
        const call = api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'checkups')
        expect(call).toBeTruthy()
        const body = call!.body as { personId: string; entities: Array<{ type: string; id: string }> }
        expect(body.personId).toBe('p1')
        expect(body.entities).toContainEqual(expect.objectContaining({ type: 'checkup_entry', id: 'e1' }))
      },
      { timeout: 10000 },
    )
  })

  it('shows rule details, source and notes in the right sidebar', async () => {
    const api = fakeBackend()
    renderApp('/checkups')
    const statusTable = await screen.findByRole('table', { name: 'Laut Katalog' }, T)
    fireEvent.click(within(statusTable).getByText('Hautkrebs-Screening'))
    expect(await screen.findByText('Eintrag für diese Regel erfassen')).toBeInTheDocument()
    expect(screen.getByText('Intervall abgelaufen')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    const link = await screen.findByRole('link', { name: /Originalquelle öffnen/ })
    expect(link).toHaveAttribute('href', 'https://www.g-ba.de/example-synthetic')
    expect(screen.getByText(/Überprüfung bis 31\.12\.2027 vorgesehen/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    expect(await screen.findByText('Notizen zum letzten Eintrag dieser Regel')).toBeInTheDocument()
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_id') === 'e1')).toBe(true))
  })

  it('records an entry with month precision', async () => {
    const api = fakeBackend({
      'POST /api/v1/checkups/entries': (call) => ({ ...(call.body as object), id: 'new1', createdAt: '2026-12-03T10:00:00Z', updatedAt: '2026-12-03T10:00:00Z' }),
    })
    renderApp('/checkups?new=1&rule=skin_cancer_35')
    const form = await screen.findByRole('form', { name: 'Eintrag erfassen' }, T)
    expect(within(form).getByText('Demo Kind')).toHaveClass('badge', 'person')
    await waitFor(() => expect(within(form).getByLabelText('Untersuchung (Katalog)')).toHaveValue('skin_cancer_35'))
    fireEvent.change(within(form).getByLabelText('Genauigkeit'), { target: { value: 'month' } })
    fireEvent.change(within(form).getByLabelText('Monat'), { target: { value: '2023-05' } })
    const practice = within(form).getByRole('combobox', { name: 'Praxis / Ärztin' })
    fireEvent.change(practice, { target: { value: 'Praxis Synthetisch' } })
    fireEvent.blur(practice)
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/checkups/entries')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/checkups/entries')!
    expect(post.body).toMatchObject({
      personId: 'p1',
      ruleId: 'skin_cancer_35',
      doneOn: '2023-05-01',
      precision: 'month',
      providerName: 'Praxis Synthetisch',
    })
  })

  it('requires a title for free entries', async () => {
    const api = fakeBackend()
    renderApp('/checkups?new=1')
    const form = await screen.findByRole('form', { name: 'Eintrag erfassen' }, T)
    fireEvent.submit(form)
    expect(await within(form).findByRole('alert')).toHaveTextContent('Bitte einen Titel angeben')
    expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/checkups/entries')).toBe(false)
  })

  it('explains a missing date of birth', async () => {
    fakeBackend({ 'GET /api/v1/checkups/status': () => makeStatusResponse({ birthDateMissing: true }) })
    renderApp('/checkups')
    expect(await screen.findByText(/Geburtsdatum fehlt/, {}, T)).toBeInTheDocument()
  })

  it('opens an entry from a deep link', async () => {
    fakeBackend()
    renderApp('/checkups?entry=e2')
    expect(await screen.findByRole('heading', { name: 'Augenärztliche Kontrolle' }, T)).toBeInTheDocument()
    expect(screen.getByText('freier Eintrag')).toBeInTheDocument()
  })
})
