import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { demoPerson, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { normalizeHaBaseUrl } from './HomeAssistantPage'

const created = {
  id: 'ha-token-example', name: 'Home Assistant', tokenPrefix: 'demo-prefix', scopes: ['ha.read', 'ha.vitals'],
  personId: demoPerson.id, createdBy: 'u1', createdAt: '2026-01-01T10:00:00Z', lastUsedAt: null, revokedAt: null as string | null,
}
const secret = 'synthetic-one-time-value'

describe('Home Assistant onboarding', () => {
  it('only creates a person-bound token on click; writes and sensitive scopes are opt-in', async () => {
    let tokens: object[] = []
    const fake = installFakeApi({
      'GET /api/v1/auth/tokens': () => ({ items: tokens, total: tokens.length }),
      'POST /api/v1/auth/tokens': (call) => {
        const row = { ...created, ...(call.body as object) }
        tokens = [row]
        return { ...row, token: secret }
      },
      'GET /api/v1/home_assistant/status': () => ({ apiVersion: 1, personId: demoPerson.id, capabilities: ['ha.read'] }),
    })
    renderApp('/home-assistant')
    expect(await screen.findByRole('heading', { level: 1, name: 'Home Assistant' }, { timeout: 10000 })).toBeVisible()
    const create = await screen.findByRole('button', { name: 'Zugangstoken erstellen' })
    expect(screen.getByRole('checkbox', { name: /Vitalwerte/ })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: /Laborwerte/ })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: /Lokale KI/ })).not.toBeChecked()
    const done = screen.getByRole('checkbox', { name: /Erinnerungen abschließen/ })
    expect(done).toBeDisabled()
    const reminders = screen.getByRole('checkbox', { name: 'Erinnerungen' })
    fireEvent.click(reminders)
    expect(done).toBeEnabled()
    fireEvent.click(done)
    expect(done).toBeChecked()
    fireEvent.click(reminders)
    expect(done).not.toBeChecked()
    expect(done).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: /Laborwerte/ }))
    fireEvent.click(screen.getByRole('checkbox', { name: /Messungen übertragen/ }))
    expect(fake.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/auth/tokens')).toBe(false)
    fireEvent.click(create)
    expect(await screen.findByDisplayValue(secret)).toBeVisible()
    expect(fake.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/auth/tokens')?.body).toMatchObject({
      name: 'Home Assistant', personId: demoPerson.id, scopes: ['ha.read', 'ha.vitals', 'ha.labs', 'ha.ingest'],
    })
    expect(screen.getByRole('link', { name: 'ZIP herunterladen' })).toHaveAttribute('href', '/api/v1/home_assistant/package')
    expect(fake.calls.some((call) => call.path === '/api/v1/home_assistant/status')).toBe(false)

    // The setup URL is only descriptive; token verification never contacts it.
    fireEvent.change(screen.getByLabelText('Adresse für Home Assistant'), { target: { value: 'https://other.invalid' } })
    fireEvent.click(screen.getByRole('button', { name: 'Token lokal prüfen' }))
    expect(await screen.findByText('Token ist gültig und auf diese Person beschränkt.')).toBeVisible()
    const statusRequest = fake.spy.mock.calls.find(([input]) => input === '/api/v1/home_assistant/status')
    expect(statusRequest?.[1]).toMatchObject({ headers: { Authorization: `Bearer ${secret}` }, redirect: 'error', credentials: 'omit' })
    fireEvent.click(screen.getByRole('button', { name: 'Token ausblenden' }))
    expect(screen.queryByDisplayValue(secret)).not.toBeInTheDocument()
  }, 20000)

  it('lists only the selected person’s HA tokens and requires confirmation to revoke', async () => {
    let tokens = [created, { ...created, id: 'different-person', personId: 'p2', name: 'Different person' }, { ...created, id: 'legacy', scopes: ['ingest'], name: 'Legacy sensor' }]
    const fake = installFakeApi({
      'GET /api/v1/auth/tokens': () => ({ items: tokens, total: tokens.length }),
      'DELETE /api/v1/auth/tokens/ha-token-example': () => {
        tokens = tokens.map((token) => token.id === created.id ? { ...token, revokedAt: '2026-01-02T10:00:00Z' } : token)
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/home-assistant')
    const revoke = await screen.findByRole('button', { name: 'Widerrufen' }, { timeout: 10000 })
    expect(screen.queryByText('Different person')).not.toBeInTheDocument()
    expect(screen.queryByText('Legacy sensor')).not.toBeInTheDocument()
    fireEvent.click(revoke)
    const dialog = screen.getByRole('dialog')
    expect(fake.calls.some((call) => call.method === 'DELETE')).toBe(false)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Widerrufen' }))
    await waitFor(() => expect(fake.calls.some((call) => call.method === 'DELETE' && call.path === '/api/v1/auth/tokens/ha-token-example')).toBe(true))
    expect(await screen.findByText('Widerrufen', { selector: 'span.badge' })).toBeVisible()
  }, 20000)

  it('cannot issue tokens without write permission', async () => {
    const fake = installFakeApi({ 'GET /api/v1/persons': () => ({ items: [{ ...demoPerson, canWrite: false }], total: 1 }) })
    renderApp('/home-assistant')
    expect(await screen.findByText('Keine Schreibberechtigung', {}, { timeout: 10000 })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Zugangstoken erstellen' })).not.toBeInTheDocument()
    expect(fake.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/auth/tokens')).toBe(false)
  }, 20000)

  it('discards the one-time token when switching to another person', async () => {
    const another = { ...demoPerson, id: 'p2', displayName: 'Demo Erwachsen', slug: 'demo-erwachsen' }
    const fake = installFakeApi({
      'GET /api/v1/persons': () => ({ items: [demoPerson, another], total: 2 }),
      'POST /api/v1/auth/tokens': (call) => ({ ...created, ...(call.body as object), token: secret }),
    })
    renderApp('/home-assistant')
    fireEvent.click(await screen.findByRole('button', { name: 'Zugangstoken erstellen' }, { timeout: 10000 }))
    expect(await screen.findByDisplayValue(secret)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: demoPerson.displayName }))
    fireEvent.click(await screen.findByRole('menuitemradio', { name: another.displayName }))
    await waitFor(() => expect(screen.queryByDisplayValue(secret)).not.toBeInTheDocument())
    expect(screen.getByText('Nur für Demo Erwachsen · nicht für andere Personen')).toBeVisible()
    expect(fake.calls.filter((call) => call.method === 'POST' && call.path === '/api/v1/auth/tokens')).toHaveLength(1)
  }, 20000)

  it('accepts origin-only setup addresses and rejects secrets/paths', () => {
    expect(normalizeHaBaseUrl('https://akte.home.arpa/')).toBe('https://akte.home.arpa')
    expect(normalizeHaBaseUrl('http://127.0.0.1:8000')).toBe('http://127.0.0.1:8000')
    expect(normalizeHaBaseUrl('https://user:password@akte.home.arpa')).toBeNull()
    expect(normalizeHaBaseUrl('https://akte.home.arpa/api/v1')).toBeNull()
    expect(normalizeHaBaseUrl('https://akte.home.arpa/?token=demo')).toBeNull()
    expect(normalizeHaBaseUrl('javascript:alert(1)')).toBeNull()
  })
})
