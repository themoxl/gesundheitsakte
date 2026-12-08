import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { allSettingsPanels } from '@/core/registry'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'

const WAIT = { timeout: 8000 }

describe('Einstellungen › Thea', () => {
  it('is registered as a settings panel', () => {
    expect(allSettingsPanels().some((p) => p.id === 'thea' && p.label === 'thea:settings.title')).toBe(true)
  })

  it('saves AI statements, module toggles and device preferences', async () => {
    const saved = { enabled: true, modules: {}, proactiveAi: false, aiStatements: false }
    const api = installFakeApi({
      'GET /api/v1/thea/settings': () => saved,
      'PUT /api/v1/thea/settings': (call) => Object.assign(saved, call.body as object),
      'DELETE /api/v1/thea/statements/dismissed': () => ({ ok: true }),
    })
    renderApp('/settings?tab=module-thea')
    const ai = await screen.findByRole('checkbox', { name: 'KI-Aussagen erlauben („Thea genauer fragen“)' }, WAIT)
    expect(screen.getByRole('checkbox', { name: 'Lokale KI-Aussagen automatisch erstellen' })).toBeDisabled()
    fireEvent.click(ai)
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/thea/settings')?.body).toEqual({ aiStatements: true }))
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Lokale KI-Aussagen automatisch erstellen' })).not.toBeDisabled())
    fireEvent.click(screen.getByRole('radio', { name: /Orbit/ }))
    expect(JSON.parse(localStorage.getItem('gesundheitsakte.thea.v1') ?? '{}').concept).toBe('orbit')
    fireEvent.click(screen.getByRole('button', { name: 'Ausgeblendete Aussagen zurücksetzen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/thea/statements/dismissed')).toBe(true))
  })
})
