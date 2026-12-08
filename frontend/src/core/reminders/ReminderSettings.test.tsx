import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { feedUrls } from './CalendarSettings'

const T = { timeout: 10000 }
const SECRET = 'ga_synthetic-calendar-key'

const notify = {
  digestEnabled: false,
  digestHour: 7,
  digestDetails: false,
  dueSoonDays: 14,
  icalPersonNames: true,
  icalDetails: false,
  lastDigest: null,
  nextDigest: null,
  lastSync: { at: '2026-01-02T02:30:00Z', persons: 2, created: 1 },
  nextSync: '2026-01-03T02:30:00Z',
}

describe('reminder settings panels', () => {
  it('builds feed URLs (Basic auth recommended, query form as fallback)', () => {
    const urls = feedUrls(SECRET, '/api/v1/reminders/calendar.ics', { protocol: 'https:', host: 'akte.example', origin: 'https://akte.example' })
    expect(urls.basic).toBe(`https://kalender:${SECRET}@akte.example/api/v1/reminders/calendar.ics`)
    expect(urls.query).toBe(`https://akte.example/api/v1/reminders/calendar.ics?token=${SECRET}`)
    expect(urls.plain).toBe('https://akte.example/api/v1/reminders/calendar.ics')
  })

  it('creates a calendar token and shows it once with the feed addresses', async () => {
    let tokens: unknown[] = []
    const api = installFakeApi({
      'GET /api/v1/reminders/calendar-tokens': () => tokens,
      'POST /api/v1/reminders/calendar-tokens': (call) => {
        const created = {
          id: 't1',
          name: (call.body as { name: string }).name,
          tokenPrefix: 'ga_synthe',
          personId: (call.body as { personId: string | null }).personId,
          createdAt: '2026-01-01T00:00:00Z',
          lastUsedAt: null,
          revokedAt: null,
        }
        tokens = [created]
        return { ...created, token: SECRET, feedPath: '/api/v1/reminders/calendar.ics' }
      },
      'DELETE /api/v1/auth/tokens/*': () => new Response(null, { status: 204 }),
    })
    renderApp('/settings?tab=module-reminders-calendar')
    const create = await screen.findByRole('button', { name: 'Kalender-Abo anlegen' }, T)
    expect(await screen.findByText('Noch kein Kalender-Abo.', {}, T)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'Kalender Handy' } })
    fireEvent.click(create)
    expect(await screen.findByText('Kalender-Abo „Kalender Handy“', {}, T)).toBeInTheDocument()
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/reminders/calendar-tokens')!.body
    expect(body).toEqual({ name: 'Kalender Handy', personId: null })
    expect(screen.getByLabelText('Adresse mit Anmeldung (empfohlen)')).toHaveTextContent(`kalender:${SECRET}@`)
    expect(screen.getByLabelText('Adresse mit Schlüssel im Link')).toHaveTextContent(`?token=${SECRET}`)
    const list = await screen.findByRole('table', {}, T)
    fireEvent.click(within(list).getByRole('button', { name: 'Widerrufen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/auth/tokens/t1')).toBe(true), T)
    fireEvent.click(screen.getByRole('button', { name: 'Ausblenden' }))
    expect(screen.queryByText(new RegExp(`\\?token=${SECRET}`))).not.toBeInTheDocument()
  })

  it('manages Apprise channels, test send, preview and digest settings', async () => {
    let channels: unknown[] = []
    const api = installFakeApi({
      'GET /api/v1/reminders/notify-settings': () => notify,
      'PUT /api/v1/reminders/notify-settings': (call) => ({ ...notify, ...(call.body as object) }),
      'GET /api/v1/reminders/channels': () => channels,
      'POST /api/v1/reminders/channels': (call) => {
        const body = call.body as { label: string; url: string }
        const channel = { id: 'c1', label: body.label, urlMasked: 'ntfy://•••', enabled: true, lastSentAt: null, lastError: null, createdAt: '2026-01-01T00:00:00Z' }
        channels = [channel]
        return channel
      },
      'POST /api/v1/reminders/channels/c1/test': () => ({ sent: true, count: 0, reason: null, error: null }),
      'GET /api/v1/reminders/digest/preview': () => ({ title: 'Gesundheitsakte: 1 Erinnerung fällig', body: 'Bald fällig:\n• Demo Kind: Synthetischer Termin', count: 1 }),
    })
    renderApp('/settings?tab=module-reminders-notify')
    expect(await screen.findByText('Tägliche Zusammenfassung', {}, T)).toBeInTheDocument()
    expect(await screen.findByText('Noch kein Kanal eingerichtet.', {}, T)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Bezeichnung'), { target: { value: 'Handy' } })
    fireEvent.change(screen.getByLabelText('Apprise-Adresse'), { target: { value: 'ntfy://synthetisches-thema' } })
    fireEvent.click(screen.getByRole('button', { name: 'Kanal hinzufügen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/reminders/channels')).toBe(true), T)
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/reminders/channels')!.body).toEqual({
      label: 'Handy',
      url: 'ntfy://synthetisches-thema',
      enabled: true,
    })
    expect(await screen.findByText('ntfy://•••', {}, T)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Test senden' }))
    expect(await screen.findByText('Testnachricht gesendet.', {}, T)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Vorschau anzeigen' }))
    expect(await screen.findByText(/Synthetischer Termin/, {}, T)).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Zusammenfassung senden'))
    fireEvent.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PUT' && c.path === '/api/v1/reminders/notify-settings')).toBe(true), T)
    expect(api.calls.find((c) => c.method === 'PUT')!.body).toMatchObject({ digestEnabled: true, digestDetails: false, digestHour: 7 })
  })

  it('renders the "Fällig" widget on the start page and completes a reminder', async () => {
    const api = installFakeApi({
      'GET /api/v1/reminders/counts': () => ({ open: 1, dueSoon: 0, overdue: 1, snoozed: 0, done: 0, dismissed: 0, dueSoonDays: 14 }),
      'GET /api/v1/reminders': () => ({
        items: [
          {
            id: 'w1', personId: 'p1', sourceModule: 'manual', key: 'k', origin: 'manual', targetType: null, targetId: null,
            title: 'Synthetische Fälligkeit', details: null, dueAt: '2020-02-01T09:00:00Z', rrule: null, status: 'open',
            snoozedUntil: null, doneAt: null, createdAt: '2020-01-01T09:00:00Z',
          },
        ],
        total: 1,
      }),
      'POST /api/v1/reminders/w1/status': () => ({ id: 'w1', status: 'done', next: null }),
    })
    renderApp('/')
    expect(await screen.findByRole('heading', { level: 3, name: 'Fällig' }, T)).toBeInTheDocument()
    const links = await screen.findAllByRole('link', { name: 'Synthetische Fälligkeit' }, T)
    const item = links.find((a) => a.getAttribute('href') === '/reminders?reminder=w1')!
    expect(item).toBeTruthy()
    fireEvent.click(within(item.closest('li')!).getByRole('button', { name: /Erledigt/ }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/reminders/w1/status')).toBe(true), T)
  })
})
