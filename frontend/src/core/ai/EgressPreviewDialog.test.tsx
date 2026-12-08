import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { ToastProvider } from '@/core/ui'
import { installFakeApi } from '@/test/fakeApi'
import { useAiRun } from './useEgressPreview'

const preview = {
  id: 'prev1',
  sha256: 'a'.repeat(64),
  expiresAt: '2026-12-03T12:10:00Z',
  purpose: 'imaging.slices',
  personId: 'p1',
  provider: { id: 'prov2', name: 'Claude', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
  method: 'POST',
  url: 'https://api.anthropic.com/v1/messages',
  task: 'vision',
  bytes: 4096,
  system: 'Antworte kurz.',
  messages: [{ role: 'user', text: 'Synthetische Frage zur Schicht' }],
  images: [{ label: 'Schicht 12', mime: 'image/png', bytes: 2000, sha256: 'b'.repeat(64), thumbnail: null }],
  schema: null,
  payloadText: '{"model":"claude-sonnet-5-5","messages":"<Bild 1: sha256 bbbb…>"}',
  requiresConfirmation: true,
}

function Harness() {
  const ai = useAiRun()
  const [answer, setAnswer] = useState('')
  return (
    <>
      <button
        type="button"
        onClick={() =>
          void ai
            .run({ purpose: 'imaging.slices', personId: 'p1', task: 'vision', messages: [{ role: 'user', content: 'Synthetische Frage zur Schicht' }] })
            .then((result) => setAnswer(result?.text ?? 'abgebrochen'))
        }
      >
        fragen
      </button>
      <output data-testid="answer">{answer}</output>
      {ai.dialog}
    </>
  )
}

function renderHarness() {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <ToastProvider>
        <Harness />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('EgressPreviewDialog via useAiRun', () => {
  it('shows the exact package for cloud and runs only the confirmed preview', async () => {
    const api = installFakeApi({
      'POST /api/v1/ai/preview': () => preview,
      'POST /api/v1/ai/run': () => ({ text: 'Antwort', data: null, model: 'claude-sonnet-5-5', usage: { inputTokens: 1, outputTokens: 1 }, previewId: 'prev1' }),
    })
    renderHarness()
    fireEvent.click(screen.getByRole('button', { name: 'fragen' }))
    const dialog = await screen.findByTestId('egress-preview', {}, { timeout: 10000 })
    expect(dialog).toHaveTextContent('Claude')
    expect(dialog).toHaveTextContent('api.anthropic.com')
    expect(dialog).toHaveTextContent('Synthetische Frage zur Schicht')
    expect(dialog).toHaveTextContent('Schicht 12')
    expect(screen.getByTestId('egress-payload')).toHaveTextContent('<Bild 1: sha256 bbbb…>')
    expect(api.calls.some((c) => c.path === '/api/v1/ai/run')).toBe(false)
    fireEvent.click(await screen.findByRole('button', { name: 'Senden' }, { timeout: 10000 }))
    await waitFor(() => expect(screen.getByTestId('answer')).toHaveTextContent('Antwort'), { timeout: 10000 })
    expect(api.calls.find((c) => c.path === '/api/v1/ai/run')?.body).toEqual({ previewId: 'prev1', sha256: 'a'.repeat(64) })
  })

  it('cancel sends nothing', async () => {
    const api = installFakeApi({ 'POST /api/v1/ai/preview': () => preview })
    renderHarness()
    fireEvent.click(screen.getByRole('button', { name: 'fragen' }))
    await screen.findByTestId('egress-preview', {}, { timeout: 10000 })
    fireEvent.click(await screen.findByRole('button', { name: 'Abbrechen' }, { timeout: 10000 }))
    await waitFor(() => expect(screen.getByTestId('answer')).toHaveTextContent('abgebrochen'), { timeout: 10000 })
    expect(api.calls.some((c) => c.path === '/api/v1/ai/run')).toBe(false)
  })
})
