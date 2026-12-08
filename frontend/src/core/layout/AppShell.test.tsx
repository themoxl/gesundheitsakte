import { fireEvent, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { clearAll, enable } from '@/modules/emergency/offline'
import { demoPerson, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'

const offline = () => {
  throw new TypeError('Failed to fetch')
}

describe('app shell', () => {
  it('renders top bar, person switcher, registry navigation and the start page', async () => {
    installFakeApi()
    renderApp('/')
    expect(await screen.findByRole('heading', { level: 1, name: 'Start' }, { timeout: 10000 })).toBeInTheDocument()
    const banner = screen.getByRole('banner')
    expect(within(banner).getByText('Gesundheitsakte')).toBeInTheDocument()
    expect(within(banner).getByRole('button', { name: /Demo Kind/ })).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Menü' })
    expect(within(nav).getByText('Übersicht')).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: /Dokumente/ })).toHaveAttribute('href', '/documents')
    expect(document.querySelector('.workspace')).toHaveAttribute('data-left', 'full')
  })

  it('switches between a module navigation and all areas without leaving the current page', async () => {
    installFakeApi({ 'GET /api/v1/vitals/overview': () => [] })
    const { router } = renderApp('/vitals')
    const vitals = await screen.findByRole('navigation', { name: 'Messarten' })
    expect(within(vitals).getByRole('link', { name: 'Übersicht' })).toHaveAttribute('aria-current', 'page')
    expect(within(vitals).getByRole('link', { name: 'Blutdruck' })).toHaveAttribute('href', '/vitals/bp')
    expect(screen.queryByRole('navigation', { name: 'Menü' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Alle Bereiche' }))
    const mainNav = screen.getByRole('navigation', { name: 'Menü' })
    expect(router.state.location.pathname).toBe('/vitals')
    expect(within(mainNav).getByRole('link', { name: /Dokumente/ })).toBeInTheDocument()

    fireEvent.click(within(mainNav).getByRole('link', { name: 'Vitalwerte' }))
    expect(await screen.findByRole('navigation', { name: 'Messarten' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Alle Bereiche' }))
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Menü' })).getByRole('link', { name: /^Labor/ }))
    const lab = await screen.findByRole('navigation', { name: 'Labor' })
    expect(within(lab).getByRole('link', { name: 'Übersicht' })).toHaveAttribute('aria-current', 'page')
    expect(within(lab).getByRole('link', { name: 'Vergleich' })).toHaveAttribute('href', '/labs/compare')
  })

  it('redirects to setup on first run', async () => {
    installFakeApi({ 'GET /api/v1/auth/status': () => ({ needsSetup: true, authenticated: false }) })
    renderApp('/')
    expect(await screen.findByRole('heading', { name: 'Einrichtung' }, { timeout: 10000 })).toBeInTheDocument()
  })

  it('redirects to login without a session', async () => {
    installFakeApi({ 'GET /api/v1/auth/status': () => ({ needsSetup: false, authenticated: false }) })
    renderApp('/documents')
    expect(await screen.findByRole('heading', { name: 'Anmelden' }, { timeout: 10000 })).toBeInTheDocument()
  })

  it('mounts the live top bar search and shows the demo banner on a demo instance', async () => {
    const api = installFakeApi({ 'GET /api/v1/demo/status': () => ({ demo: true, seededAt: null, label: 'Familie Beispiel' }) })
    renderApp('/')
    expect(await screen.findByText(/Demo-Modus/, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(document.querySelector('.topbar .topbar-search input')).not.toBeNull()
    expect(api.calls.some((c) => c.path === '/api/v1/demo/status')).toBe(true)
  })

  it('shows no demo banner without the demo marker', async () => {
    installFakeApi({ 'GET /api/v1/demo/status': () => ({ demo: false }) })
    renderApp('/')
    expect(await screen.findByRole('heading', { level: 1, name: 'Start' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.queryByText(/Demo-Modus/)).toBeNull()
  })

  it('offline: renders only the emergency summary from the offline copy of this device', async () => {
    await clearAll()
    await enable('p1', {
      person: { id: 'p1', displayName: demoPerson.displayName, birthDate: null, bloodGroup: 'A Rh+', color: 'person-2', emergencyContacts: [] },
      purpose: 'emergency',
      generatedAt: '2026-01-01T00:00:00Z',
      sections: [
        { key: 'fake', titleKey: 'fakemod:summary.x', title: 'Synthetischer Abschnitt', module: 'fakemod', order: 10, emptyText: 'Nichts (synthetisch)', items: [] },
      ],
    })
    installFakeApi({ 'GET /api/v1/auth/status': offline, 'GET /api/v1/summary/*': offline, 'GET /api/v1/persons': offline })
    renderApp('/emergency')
    expect(await screen.findByText(/Keine Verbindung zum Server/, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Abschnitt')).toBeInTheDocument()
    expect(screen.getByText('Offline')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Menü' })).toBeNull()
    await clearAll()
  })

  it('offline: other routes point to the emergency summary instead of the login', async () => {
    installFakeApi({ 'GET /api/v1/auth/status': offline })
    renderApp('/labs')
    expect(await screen.findByText('Server nicht erreichbar', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Notfallübersicht öffnen' })).toHaveAttribute('href', '/emergency')
    expect(screen.queryByRole('heading', { name: 'Anmelden' })).toBeNull()
  })
})
