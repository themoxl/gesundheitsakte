import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { AuthProvider } from '@/core/auth/AuthProvider'
import { PersonProvider } from '@/core/persons/PersonProvider'
import { installFakeApi } from '@/test/fakeApi'
import { TheaDock } from './TheaDock'
import { TheaRoot, useThea } from './TheaRoot'
import { useTheaContext } from './useTheaContext'

function LabsPage({ code }: { code: string }) {
  useTheaContext({
    module: 'labs',
    screen: 'trend',
    personId: 'p1',
    entities: [{ type: 'observation_code', id: code, label: code.toUpperCase() }],
    range: { from: '2013-01-01', to: '2026-12-03' },
    viewText: `Labor › Verlauf › ${code}`,
  })
  return <p>labs</p>
}

function CurrentModule() {
  const { context } = useThea()
  return <output data-testid="ctx">{context ? `${context.module}/${context.screen}` : 'none'}</output>
}

function Harness() {
  const [showDetail, setShowDetail] = useState(false)
  return (
    <QueryClientProvider client={createQueryClient()}>
      <AuthProvider>
        <PersonProvider>
          <TheaRoot>
            <LabsPage code="hba1c" />
            {showDetail && <DetailPage />}
            <button type="button" onClick={() => setShowDetail((v) => !v)}>
              toggle
            </button>
            <CurrentModule />
            <TheaDock />
          </TheaRoot>
        </PersonProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

function DetailPage() {
  useTheaContext({ module: 'documents', screen: 'detail', personId: 'p1' })
  return null
}

describe('useTheaContext', () => {
  it('posts the debounced context (camelCase) to /api/v1/thea/statements and renders statements', async () => {
    const api = installFakeApi({
      'POST /api/v1/thea/statements': () => ({
        statements: [
          {
            id: 's1', kind: 'fakt', tone: 'neutral', text: 'HbA1c: letzter Wert [Q1].', origin: 'regel', module: 'labs',
            sources: [{ id: 'Q1', kind: 'observation', ref: { type: 'observation', id: 'o1', label: 'Laborbefund' }, locator: null, excerpt: null }],
            target: null, actions: [],
          },
        ],
        dataVersion: 3,
        ai: { state: 'off', jobId: null },
      }),
    })
    localStorage.setItem('gesundheitsakte.thea.v1', JSON.stringify({ open: true }))
    render(<Harness />)
    await waitFor(() => expect(screen.getByTestId('ctx')).toHaveTextContent('labs/trend'), { timeout: 10000 })
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/thea/statements')).toBe(true), { timeout: 10000 })
    const call = api.calls.find((c) => c.path === '/api/v1/thea/statements')!
    expect(call.method).toBe('POST')
    expect(call.body).toEqual({
      module: 'labs',
      screen: 'trend',
      personId: 'p1',
      entities: [{ type: 'observation_code', id: 'hba1c', label: 'HBA1C' }],
      selection: null,
      range: { from: '2013-01-01', to: '2026-12-03' },
      field: null,
      viewText: 'Labor › Verlauf › hba1c',
    })
    expect(await screen.findByText('HbA1c: letzter Wert [Q1].')).toBeInTheDocument()
    expect(screen.getByText(/Q1 · Laborbefund/)).toBeInTheDocument()
  })

  it('the last mounted context wins and unmount restores the previous one', async () => {
    installFakeApi()
    render(<Harness />)
    await waitFor(() => expect(screen.getByTestId('ctx')).toHaveTextContent('labs/trend'), { timeout: 10000 })
    screen.getByRole('button', { name: 'toggle' }).click()
    await waitFor(() => expect(screen.getByTestId('ctx')).toHaveTextContent('documents/detail'), { timeout: 10000 })
    screen.getByRole('button', { name: 'toggle' }).click()
    await waitFor(() => expect(screen.getByTestId('ctx')).toHaveTextContent('labs/trend'), { timeout: 10000 })
  })
})
