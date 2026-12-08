import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { jsonError, makeCapture, testDocument, testPreview, testSchema } from './testData'

describe('capture list page', () => {
  it('lists captures of the active person and publishes the Thea context', async () => {
    const api = installFakeApi({
      'GET /api/v1/capture': () => ({ items: [makeCapture()], total: 1 }),
      'GET /api/v1/capture/counts': () => ({ review: 1, extracting: 0, error: 0 }),
      'GET /api/v1/capture/schemas': () => [testSchema],
      'GET /api/v1/documents': () => ({ items: [testDocument], total: 1 }),
    })
    renderApp('/capture')
    expect(await screen.findByRole('cell', { name: 'Testeinträge' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('KI-Vorschlag prüfen')).toHaveClass('ki')
    expect(screen.getByRole('cell', { name: 'Synthetischer Befund' })).toBeInTheDocument()
    const listCall = api.calls.find((c) => c.path === '/api/v1/capture' && c.method === 'GET')
    expect(listCall?.query.get('person_id')).toBe('p1')
    expect(listCall?.query.get('status')).toBe('review')
    await waitFor(() =>
      expect(
        api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'capture')?.body,
      ).toMatchObject({ module: 'capture', screen: 'list', personId: 'p1' }),
      { timeout: 10000 },
    )
  })

  it('starts a cloud extraction only after the egress preview was confirmed', async () => {
    const extractBodies: unknown[] = []
    const api = installFakeApi({
      'GET /api/v1/capture': () => ({ items: [], total: 0 }),
      'GET /api/v1/capture/counts': () => ({ review: 0, extracting: 0, error: 0 }),
      'GET /api/v1/capture/schemas': () => [testSchema],
      'GET /api/v1/documents': () => ({ items: [testDocument], total: 1 }),
      'POST /api/v1/capture/extract': (call) => {
        extractBodies.push(call.body)
        const body = call.body as { previewId?: string }
        if (!body.previewId) return jsonError(428, 'preview_required')
        return makeCapture({ id: 'c2', status: 'extracting', payload: {}, checks: [] })
      },
      'POST /api/v1/capture/extract/preview': () => ({ preview: testPreview, strategy: 'text', pages: 1 }),
      'GET /api/v1/capture/c2': () => makeCapture({ id: 'c2', status: 'extracting', payload: {}, checks: [] }),
    })
    renderApp('/capture')
    const documentSelect = await screen.findByLabelText('Dokument', {}, { timeout: 10000 })
    await screen.findByRole('option', { name: /Synthetischer Befund/ }, { timeout: 10000 })
    fireEvent.change(documentSelect, { target: { value: 'd1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Erfassung starten' }))
    const dialog = await screen.findByTestId('egress-preview', {}, { timeout: 10000 })
    expect(dialog).toHaveTextContent('Cloud Test')
    expect(dialog).toHaveTextContent('Dokument: Kontrolltermin am 12.03.2026')
    expect(extractBodies).toHaveLength(1)
    fireEvent.click(await screen.findByRole('button', { name: 'Senden' }, { timeout: 10000 }))
    await waitFor(() => expect(extractBodies).toHaveLength(2), { timeout: 10000 })
    expect(extractBodies[1]).toEqual({ documentId: 'd1', kind: 'test.entries', previewId: 'pv1', previewSha256: testPreview.sha256 })
    expect(api.calls.some((c) => c.path === '/api/v1/capture/extract/preview')).toBe(true)
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/capture/c2')).toBe(true), { timeout: 10000 })
  })

  it('cancelling the preview sends nothing', async () => {
    const extractBodies: unknown[] = []
    installFakeApi({
      'GET /api/v1/capture/schemas': () => [testSchema],
      'GET /api/v1/documents': () => ({ items: [testDocument], total: 1 }),
      'POST /api/v1/capture/extract': (call) => {
        extractBodies.push(call.body)
        return jsonError(428, 'preview_required')
      },
      'POST /api/v1/capture/extract/preview': () => ({ preview: testPreview, strategy: 'text', pages: 1 }),
    })
    renderApp('/capture')
    const documentSelect = await screen.findByLabelText('Dokument', {}, { timeout: 10000 })
    await screen.findByRole('option', { name: /Synthetischer Befund/ }, { timeout: 10000 })
    fireEvent.change(documentSelect, { target: { value: 'd1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Erfassung starten' }))
    await screen.findByTestId('egress-preview', {}, { timeout: 10000 })
    fireEvent.click(await screen.findByRole('button', { name: 'Abbrechen' }, { timeout: 10000 }))
    await waitFor(() => expect(screen.queryByTestId('egress-preview')).toBeNull(), { timeout: 10000 })
    expect(extractBodies).toHaveLength(1)
  })

  it('shows the local-only refusal with the person name', async () => {
    installFakeApi({
      'GET /api/v1/capture/schemas': () => [testSchema],
      'GET /api/v1/documents': () => ({ items: [testDocument], total: 1 }),
      'POST /api/v1/capture/extract': () =>
        new Response(JSON.stringify({ detail: { code: 'local_only', message: 'x', scope: 'person', personName: 'Demo Kind' } }), {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        }),
    })
    renderApp('/capture')
    const documentSelect = await screen.findByLabelText('Dokument', {}, { timeout: 10000 })
    await screen.findByRole('option', { name: /Synthetischer Befund/ }, { timeout: 10000 })
    fireEvent.change(documentSelect, { target: { value: 'd1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Erfassung starten' }))
    expect(await screen.findByText('Für Demo Kind gilt „Nur lokal“.', {}, { timeout: 10000 })).toBeInTheDocument()
  })
})
