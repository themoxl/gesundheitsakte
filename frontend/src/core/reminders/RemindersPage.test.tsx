import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import remindersModule from './module'

const T = { timeout: 10000 }

function reminder(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id,
    personId: 'p1',
    sourceModule: 'checkups',
    key: `checkups:${id}`,
    origin: 'generated',
    targetType: null,
    targetId: null,
    title: `Synthetische Erinnerung ${id}`,
    details: null,
    dueAt: '2020-01-10T09:00:00Z',
    rrule: null,
    status: 'open',
    snoozedUntil: null,
    doneAt: null,
    createdAt: '2020-01-01T09:00:00Z',
    ...overrides,
  }
}

const counts = { open: 2, dueSoon: 1, overdue: 1, snoozed: 0, done: 3, dismissed: 0, dueSoonDays: 14 }

function fake(extra: Record<string, (call: FakeCall) => unknown> = {}) {
  return installFakeApi({
    'GET /api/v1/reminders/counts': () => counts,
    'GET /api/v1/reminders': (call) =>
      call.query.get('view') === 'overdue'
        ? { items: [reminder('r1')], total: 1 }
        : { items: [reminder('r1'), reminder('r2', { dueAt: '2099-05-01T09:00:00Z', origin: 'manual', sourceModule: 'manual', rrule: 'FREQ=YEARLY' })], total: 2 },
    'POST /api/v1/reminders/*': (call) => ({
      ...reminder(call.path.split('/')[4], { status: (call.body as { status: string }).status }),
      next: (call.body as { status: string }).status === 'done' ? reminder('r9', { dueAt: '2099-01-10T09:00:00Z' }) : null,
    }),
    ...extra,
  })
}

describe('reminders module', () => {
  it('declares nav, route, widget and settings panels', () => {
    expect(remindersModule.id).toBe('reminders')
    expect(remindersModule.nav?.[0]).toMatchObject({ to: '/reminders', icon: 'bell', group: 'overview' })
    expect(remindersModule.routes?.map((r) => r.path)).toEqual(['reminders'])
    expect(remindersModule.dashboardWidgets?.[0].id).toBe('reminders-due')
    expect(remindersModule.settingsPanels?.map((p) => p.id)).toEqual(['reminders-calendar', 'reminders-notify'])
    expect(remindersModule.settingsPanels?.[1].adminOnly).toBe(true)
  })

  it('shows status chips with counts, the overdue badge and switches views', async () => {
    const api = fake()
    renderApp('/reminders')
    expect(await screen.findByRole('heading', { level: 1, name: 'Erinnerungen' }, T)).toBeInTheDocument()
    expect(await screen.findByText('Synthetische Erinnerung r1', {}, T)).toBeInTheDocument()
    const chips = screen.getByRole('group', { name: 'Status' })
    expect(within(chips).getByRole('button', { name: /Überfällig/ })).toHaveTextContent('1')
    expect(within(chips).getByRole('button', { name: /Erledigt/ })).toHaveTextContent('3')
    expect(screen.getAllByText('überfällig').length).toBeGreaterThan(0)
    expect(screen.getByText('wiederholt sich')).toBeInTheDocument()
    fireEvent.click(within(chips).getByRole('button', { name: /Überfällig/ }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/reminders' && c.query.get('view') === 'overdue')).toBe(true), T)
    await waitFor(
      () => expect(api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'reminders')).toBeTruthy(),
      T,
    )
  })

  it('sends done, snooze and dismiss with the right bodies', async () => {
    const api = fake()
    renderApp('/reminders')
    const table = await screen.findByRole('table', {}, T)
    const row = within(table).getByText('Synthetische Erinnerung r1').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Erledigt' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/reminders/r1/status')).toBe(true), T)
    const done = api.calls.find((c) => c.path === '/api/v1/reminders/r1/status')!
    expect(done.body).toEqual({ status: 'done', snoozedUntil: null })
    expect(await screen.findByText(/Nächster Termin am/, {}, T)).toBeInTheDocument()

    fireEvent.click(within(row).getByRole('button', { name: 'Verschieben' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Morgen' }, T))
    await waitFor(() => expect(api.calls.some((c) => (c.body as { status?: string })?.status === 'snoozed')).toBe(true), T)
    const snooze = api.calls.find((c) => (c.body as { status?: string })?.status === 'snoozed')!
    const until = new Date((snooze.body as { snoozedUntil: string }).snoozedUntil)
    expect(until.getTime()).toBeGreaterThan(Date.now())

    fireEvent.click(within(row).getByRole('button', { name: 'Verwerfen' }))
    await waitFor(() => expect(api.calls.some((c) => (c.body as { status?: string })?.status === 'dismissed')).toBe(true), T)
  })

  it('creates a manual repeating reminder', async () => {
    const api = fake({
      'POST /api/v1/reminders': (call) => reminder('r5', { ...(call.body as object), origin: 'manual', sourceModule: 'manual' }),
    })
    renderApp('/reminders')
    fireEvent.click(await screen.findByRole('button', { name: 'Neue Erinnerung' }, T))
    const dialog = await screen.findByRole('dialog', {}, T)
    fireEvent.change(within(dialog).getByLabelText('Titel'), { target: { value: 'Synthetischer Kontrolltermin' } })
    fireEvent.change(within(dialog).getByLabelText(/Wiederholung/), { target: { value: 'yearly' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/reminders')).toBe(true), T)
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/reminders')!.body as Record<string, unknown>
    expect(body).toMatchObject({ personId: 'p1', title: 'Synthetischer Kontrolltermin', rrule: 'FREQ=YEARLY', details: null })
    expect(new Date(body.dueAt as string).getTime()).toBeGreaterThan(Date.now())
    expect(await screen.findByText('Erinnerung angelegt.', {}, T)).toBeInTheDocument()
  })

  it('preselects ?reminder= and shows details with notes tab; manual ones can be edited', async () => {
    fake()
    renderApp('/reminders?reminder=r2')
    expect(await screen.findByRole('heading', { level: 3, name: 'Synthetische Erinnerung r2' }, T)).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Notizen' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Bearbeiten' })).toBeInTheDocument()
    expect(screen.getByText('Jährlich')).toBeInTheDocument()
  })

  it('shows the overdue count in the navigation', async () => {
    fake()
    renderApp('/')
    const nav = await screen.findByRole('navigation', { name: 'Menü' }, T)
    const link = await within(nav).findByRole('link', { name: /Erinnerungen/ }, T)
    await waitFor(() => expect(link.querySelector('.nav-count.alert')).toHaveTextContent('1'), T)
  })
})
