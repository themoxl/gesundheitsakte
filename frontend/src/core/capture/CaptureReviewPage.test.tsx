import { fireEvent, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { makeCapture, testDocumentDetail, testDocumentText, testSchema } from './testData'

function press(key: string, init: Record<string, unknown> = {}) {
  fireEvent.keyDown(document.activeElement ?? document.body, { key, ...init })
}

function reviewApi(overrides: Record<string, (call: FakeCall) => unknown> = {}) {
  let current: Record<string, unknown> = makeCapture()
  let version = 0
  const api = installFakeApi({
    'GET /api/v1/capture/c1': () => current,
    'GET /api/v1/capture/schemas': () => [testSchema],
    'GET /api/v1/capture/counts': () => ({ review: 1, extracting: 0, error: 0 }),
    'GET /api/v1/capture': () => ({ items: [current], total: 1 }),
    'GET /api/v1/documents/d1': () => testDocumentDetail,
    'GET /api/v1/documents/d1/text': () => testDocumentText,
    'PUT /api/v1/capture/c1/review': (call) => {
      version += 1
      current = { ...current, confirmed: (call.body as { confirmed: string[] }).confirmed, updatedAt: `2026-12-03T10:00:0${version}Z` }
      return current
    },
    'PUT /api/v1/capture/c1/payload': (call) => {
      version += 1
      current = { ...current, payload: (call.body as { payload: Record<string, unknown> }).payload, updatedAt: `2026-12-03T10:00:0${version}Z` }
      return current
    },
    'POST /api/v1/capture/c1/apply': () => {
      current = { ...current, status: 'applied', appliedAt: '2026-12-03T10:05:00Z' }
      return current
    },
    ...overrides,
  })
  return api
}

describe('capture review page', () => {
  it('renders generic fields from the schema with unverified AI values in violet', async () => {
    const api = reviewApi()
    renderApp('/capture/c1')
    const title = await screen.findByLabelText('Titel', {}, { timeout: 10000 })
    expect(title).toHaveValue('Kontrolltermin')
    expect(title.closest('.rev-field')).toHaveClass('is-ki')
    expect(screen.getByLabelText('Wert')).toHaveValue('1,5')
    expect(screen.getByText('„1.5“ steht nicht wörtlich im Text.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'S. 1' })).toBeInTheDocument()
    await waitFor(() =>
      expect(
        api.calls.some((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string; screen: string }).screen === 'review'),
      ).toBe(true),
    )
  })

  it('moves with j/k, highlights the source mark, confirms with Enter and applies with Ctrl+Enter', async () => {
    const api = reviewApi()
    const { container } = renderApp('/capture/c1')
    await screen.findByLabelText('Titel', {}, { timeout: 10000 })
    press('j')
    const titleRow = screen.getByLabelText('Titel').closest('.rev-field')!
    await waitFor(() => expect(titleRow).toHaveAttribute('aria-current', 'true'))
    await waitFor(() => expect(container.querySelector('.src-mark.active')).not.toBeNull())
    expect(container.querySelector('.src-mark.active')).toHaveClass('ki')

    press('j')
    const dateRow = screen.getByLabelText('Datum').closest('.rev-field')!
    await waitFor(() => expect(dateRow).toHaveAttribute('aria-current', 'true'))
    press('k')
    await waitFor(() => expect(titleRow).toHaveAttribute('aria-current', 'true'))
    press('j')
    await waitFor(() => expect(dateRow).toHaveAttribute('aria-current', 'true'))
    // fallback highlight: the date has no server bbox but is found in the word boxes
    await waitFor(() => expect(container.querySelector('.src-mark.active')).not.toBeNull())

    press('Enter')
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/capture/c1/review')
      expect(call?.body).toEqual({ confirmed: ['/items/0/entry_date'] })
    })
    await waitFor(() => expect(screen.getByLabelText('Datum').closest('.rev-field')).toHaveClass('is-confirmed'))
    expect(screen.getByLabelText('Datum').closest('.rev-field')).not.toHaveClass('is-ki')
    // Enter moved on to the next field
    await waitFor(() => expect(screen.getByLabelText('Wert').closest('.rev-field')).toHaveAttribute('aria-current', 'true'))

    press('Enter', { ctrlKey: true })
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/capture/c1/apply')).toBe(true))
  })

  it('editing a value saves the corrected payload and counts as verified', async () => {
    const api = reviewApi()
    renderApp('/capture/c1')
    const value = await screen.findByLabelText('Wert', {}, { timeout: 10000 })
    fireEvent.change(value, { target: { value: '2,4' } })
    expect(value.closest('.rev-field')).not.toHaveClass('is-ki')
    fireEvent.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/capture/c1/payload')
      expect(call?.body).toEqual({ payload: { items: [{ title: 'Kontrolltermin', entry_date: '2026-03-12', value: 2.4 }] } })
    })
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/capture/c1/review')?.body).toEqual({
        confirmed: ['/items/0/value'],
      }),
    )
  })

  it('shows a clear error state with retry and manual entry', async () => {
    const failed = makeCapture({ status: 'error', error: 'no_usable_text', payload: {}, checks: [], hasExtraction: false })
    const api = installFakeApi({
      'GET /api/v1/capture/c1': () => failed,
      'GET /api/v1/capture/schemas': () => [testSchema],
      'GET /api/v1/documents/d1': () => testDocumentDetail,
      'GET /api/v1/documents/d1/text': () => testDocumentText,
      'POST /api/v1/capture/c1/retry': () => ({ ...failed, status: 'extracting', error: null }),
    })
    renderApp('/capture/c1')
    expect(await screen.findByText(/keinen lesbaren Text/, {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zeile hinzufügen' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/capture/c1/retry')).toBe(true))
  })
})
