import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { AllergyReviewer } from './AllergyReviewer'
import allergiesModule from './index'

const base = {
  personId: 'p1',
  reaction: null,
  severity: null,
  since: null,
  recordedOn: null,
  providerId: null,
  providerName: null,
  providerText: null,
  note: null,
  origin: 'manual',
  sources: [],
  createdAt: '2026-03-12T10:00:00Z',
  updatedAt: '2026-03-12T10:00:00Z',
}

const rows = [
  {
    ...base,
    id: 'a1',
    substance: 'Synthetikum Alpha',
    category: 'medication',
    reaction: 'Synthetischer Ausschlag',
    severity: 'mittel',
    verification: 'physician_confirmed',
    status: 'active',
    since: '2019-05',
    sources: [{ type: 'document', id: 'd1', label: 'Synthetischer Allergiepass' }],
  },
  {
    ...base,
    id: 'a2',
    substance: 'Synthetische Nuss',
    category: 'food',
    verification: 'self_observed',
    status: 'inactive',
  },
]

describe('allergies module', () => {
  it('declares nav, routes, quick capture and reviewer', () => {
    expect(allergiesModule.id).toBe('allergies')
    expect(allergiesModule.nav?.[0]).toMatchObject({ group: 'record', order: 20, icon: 'clipboard' })
    expect(allergiesModule.routes?.map((r) => r.path)).toEqual(['allergies', 'allergies/:allergyId'])
    expect(allergiesModule.quickCapture?.[0].to).toBe('/allergies?new=1')
    expect(allergiesModule.captureReviewers?.[0].kind).toBe('allergies.allergiepass')
  })

  it('lists, filters and shows details with sources; publishes the Thea context', async () => {
    const api = installFakeApi({ 'GET /api/v1/allergies': () => ({ items: rows, total: rows.length }) })
    renderApp('/allergies')
    expect(await screen.findByText('Synthetikum Alpha', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('Synthetische Nuss')).toBeInTheDocument()
    await waitFor(
      () =>
        expect(
          api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'allergies'),
        ).toBeTruthy(),
      { timeout: 10000 },
    )

    fireEvent.click(screen.getByRole('button', { name: /nicht mehr aktiv/ }))
    expect(screen.queryByText('Synthetikum Alpha')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /^Alle/ }))

    fireEvent.click(screen.getByText('Synthetikum Alpha'))
    expect(await screen.findByText('05/2019')).toBeInTheDocument()
    expect(screen.getAllByText('ärztlich bestätigt').length).toBeGreaterThan(0)
    await waitFor(() => {
      const call = [...api.calls]
        .reverse()
        .find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'allergies')
      expect((call?.body as { selection?: { id: string } }).selection?.id).toBe('a1')
    }, { timeout: 10000 })

    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    const link = await screen.findByRole('link', { name: 'Synthetischer Allergiepass' })
    expect(link).toHaveAttribute('href', '/documents/d1')
  })

  it('creates an allergy from ?new=1 with a camelCase body', async () => {
    const api = installFakeApi({
      'GET /api/v1/allergies': () => ({ items: [], total: 0 }),
      'POST /api/v1/allergies': (call) => ({ ...base, id: 'a9', ...(call.body as object), sources: [] }),
    })
    renderApp('/allergies?new=1')
    const form = await screen.findByRole('form', { name: 'Allergie erfassen' }, { timeout: 10000 })
    fireEvent.change(within(form).getByLabelText('Substanz / Auslöser'), { target: { value: 'Synthetikum Neu' } })
    fireEvent.change(within(form).getByLabelText('Kategorie'), { target: { value: 'food' } })
    fireEvent.change(within(form).getByLabelText(/^Seit/), { target: { value: '03.2020' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/allergies')).toBeTruthy())
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/allergies')!.body
    expect(body).toMatchObject({
      personId: 'p1',
      substance: 'Synthetikum Neu',
      category: 'food',
      verification: 'self_observed',
      status: 'active',
      since: '03.2020',
      reaction: null,
    })
  })

  it('shows the empty state with one action', async () => {
    installFakeApi({ 'GET /api/v1/allergies': () => ({ items: [], total: 0 }) })
    renderApp('/allergies')
    expect(await screen.findByText('Noch keine Allergien erfasst', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /Erste Allergie erfassen/ }).length).toBeGreaterThan(0)
  })
})

describe('AllergyReviewer', () => {
  it('renders AI fields dashed, shows failing checks and edits the payload', () => {
    const onChange = vi.fn()
    const payload = {
      issued_on: '2026-03-12',
      issuer: 'Synthetische Praxis',
      entries: [
        { substance: 'Synthetikum', category: null, reaction: null, severity: null, test_text: null, recorded_on: null, include: true },
      ],
    }
    const checks = [
      { item: '/entries/0/substance', rule: 'verbatim', status: 'warn' as const, message: 'nicht wörtlich im Text' },
      { item: '/entries/0/category', rule: 'category_present', status: 'warn' as const, message: 'Kategorie fehlt' },
    ]
    const { container } = render(<AllergyReviewer captureId="c1" kind="allergies.allergiepass" payload={payload} checks={checks} onChange={onChange} />)
    expect(screen.getByText('nicht wörtlich im Text')).toBeInTheDocument()
    expect(screen.getByText('Kategorie fehlt')).toBeInTheDocument()
    expect(container.querySelectorAll('.field.is-ki').length).toBeGreaterThan(3)
    fireEvent.change(screen.getByDisplayValue('Synthetikum'), { target: { value: 'Synthetikum B' } })
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ entries: [expect.objectContaining({ substance: 'Synthetikum B', include: true })] }),
    )
    fireEvent.click(screen.getByLabelText('übernehmen'))
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ entries: [expect.objectContaining({ include: false })] }))
  })
})
