import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { clearAll, enable } from '@/modules/emergency/offline'
import { demoPerson, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { ContextPanel, Page } from './Portals'

const offline = () => {
  throw new TypeError('Failed to fetch')
}

function ContextDemo() {
  const [selected, setSelected] = useState<string | null>(null)
  return <Page title="Synthetic context test">
    <button onClick={() => setSelected('first')}>First record</button>
    <button onClick={() => setSelected('second')}>Second record</button>
    <ContextPanel initiallyOpen={false} selectionKey={selected} tabs={[{ id: 'details', content: selected }]} />
  </Page>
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

    fireEvent.click(within(mainNav).getByRole('link', { name: 'Vitalwerte & Herz' }))
    expect(await screen.findByRole('navigation', { name: 'Messarten' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Alle Bereiche' }))
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Menü' })).getByRole('link', { name: /^Labor/ }))
    const lab = await screen.findByRole('navigation', { name: 'Labor' })
    expect(within(lab).getByRole('link', { name: 'Übersicht' })).toHaveAttribute('aria-current', 'page')
    expect(within(lab).getByRole('link', { name: 'Vergleich' })).toHaveAttribute('href', '/labs/compare')
  })

  it.each(['/ecg/demo-record', '/trends'])('keeps global and cardiovascular area navigation on wide %s', async (path) => {
    vi.stubGlobal('innerWidth', 1600)
    try {
      installFakeApi({
        'GET /api/v1/vitals/overview': () => [],
        'GET /api/v1/vitals/series': () => ({ components: [], personId: 'p1', bucket: 'day', type: 'pulse', unit: '/min', truncated: false }),
      })
      renderApp(path)
      const area = await screen.findByRole('navigation', { name: 'Messarten' })
      const heart = within(area).getByRole('group', { name: 'Herz & Kreislauf' })
      for (const name of ['Blutdruck', 'Puls', 'Ruhepuls', 'EKG']) {
        expect(within(heart).getByRole('link', { name })).toBeInTheDocument()
      }
      const current = path.startsWith('/ecg') ? 'EKG' : 'Gesundheitsverläufe'
      expect(within(area).getByRole('link', { name: current })).toHaveAttribute('aria-current', 'page')
      const mainNav = screen.getByRole('navigation', { name: 'Menü' })
      expect(within(mainNav).getByRole('link', { name: 'Vitalwerte & Herz' })).toHaveAttribute('aria-current', 'page')
      expect(document.querySelector('.workspace')).toHaveAttribute('data-split-nav', 'true')
    } finally { vi.unstubAllGlobals() }
  })

  it('reopens the mobile context drawer on another record and exposes a header toggle', async () => {
    vi.stubGlobal('innerWidth', 390)
    try {
      installFakeApi()
      renderApp('/_context-test', [{ path: '_context-test', element: <ContextDemo /> }])
      const first = await screen.findByRole('button', { name: 'First record' })
      const toggle = await screen.findByRole('button', { name: 'Seitenleiste ein-/ausblenden' })
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      first.focus()
      fireEvent.click(first)
      await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'true'))
      const drawer = screen.getByRole('dialog', { name: 'Kontext' })
      expect(within(drawer).getByRole('tabpanel')).toHaveTextContent('first')
      expect(within(drawer).getByRole('tab', { name: 'Details' })).toHaveAttribute('aria-controls', within(drawer).getByRole('tabpanel').id)
      fireEvent.click(within(drawer).getByRole('button', { name: 'Zurück' }))
      await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'false'))
      expect(first).toHaveFocus()
      fireEvent.click(screen.getByRole('button', { name: 'Second record' }))
      await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'true'))
      expect(screen.getByRole('tabpanel')).toHaveTextContent('second')
      fireEvent.click(toggle)
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      fireEvent.click(toggle)
      expect(toggle).toHaveAttribute('aria-expanded', 'true')
    } finally { vi.unstubAllGlobals() }
  })

  it.each([1000, 1440])('opens an optional context only on selection at %d px', async (width) => {
    vi.stubGlobal('innerWidth', width)
    try {
      installFakeApi()
      renderApp('/_context-test', [{ path: '_context-test', element: <ContextDemo /> }])
      await screen.findByRole('heading', { name: 'Synthetic context test' })
      const workspace = document.querySelector('.workspace')!
      const toggle = await screen.findByRole('button', { name: 'Seitenleiste ein-/ausblenden' })
      expect(workspace).toHaveAttribute('data-right', 'hidden')
      fireEvent.click(screen.getByRole('button', { name: 'First record' }))
      await waitFor(() => expect(workspace).toHaveAttribute('data-right', 'open'))
      fireEvent.click(screen.getByRole('button', { name: 'Kontext schließen' }))
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      fireEvent.click(screen.getByRole('button', { name: 'Second record' }))
      await waitFor(() => expect(workspace).toHaveAttribute('data-right', 'open'))
    } finally { vi.unstubAllGlobals() }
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
