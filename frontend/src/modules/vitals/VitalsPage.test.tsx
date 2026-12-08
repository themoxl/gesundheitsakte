import { render, screen, waitFor } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { haAutomation, haRestCommand } from './IntegrationsPanel'
import { fakeOverview } from './testFixtures'
import { VitalsWidget } from './VitalsWidget'

describe('vitals overview, widget and integrations', { timeout: 30000 }, () => {
  it('shows the latest value per type with time and count, and the quick capture buttons', async () => {
    const api = installFakeApi({ 'GET /api/v1/vitals/overview': () => fakeOverview() })
    renderApp('/vitals')
    expect(await screen.findByRole('heading', { name: 'Vitalwerte', level: 1 }, { timeout: 10000 })).toBeInTheDocument()
    expect(await screen.findByText('128/82')).toBeInTheDocument()
    expect(screen.getAllByText('12 Messungen')).toHaveLength(2)
    expect(screen.getByText('Ohne Messungen:')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Gewicht' })).toBeInTheDocument()
    await waitFor(() =>
      expect(api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'vitals')).toBeTruthy(),
    )
  })

  it('renders the dashboard widget for the active person and a hint for the family view', async () => {
    installFakeApi({ 'GET /api/v1/vitals/overview': () => fakeOverview() })
    const client = createQueryClient()
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <VitalsWidget personId="p1" />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByText('128/82 mmHg · Puls 64')).toBeInTheDocument()
    rerender(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <VitalsWidget personId={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByText(/Wähle eine Person/)).toBeInTheDocument()
  })

  it('shows integration endpoints, the token hint and copy-paste configurations', async () => {
    installFakeApi({ 'GET /api/v1/vitals/ha-mappings': () => [], 'GET /api/v1/vitals/types': () => [] })
    renderApp('/vitals/integrations')
    expect(await screen.findByRole('heading', { name: 'Integrationen', level: 1 }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText(/Bereich „ingest“/)).toBeInTheDocument()
    expect(screen.getByLabelText('rest_command').textContent).toContain('/api/v1/ingest/home-assistant')
    expect(await screen.findByText('Noch keine Sensoren zugeordnet.')).toBeInTheDocument()
    expect(haRestCommand('https://akte.example')).toContain('Authorization: "Bearer ga_DEIN_TOKEN"')
    expect(haAutomation).toContain('rest_command.gesundheitsakte_vital')
  })
})
