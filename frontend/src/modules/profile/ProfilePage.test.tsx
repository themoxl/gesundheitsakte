import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { demoPerson, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { navSections } from '@/core/registry'
import { safeWebsite, telHref } from './api'
import profileModule from './index'
import { ExpiryBadge } from './parts'

const stamp = { createdAt: '2026-03-12T10:00:00Z', updatedAt: '2026-03-12T10:00:00Z' }
const MEMBER_NUMBER = 'Z990000015'

function insurance(over: Record<string, unknown> = {}) {
  return {
    id: 'i1',
    personId: 'p1',
    kind: 'gkv',
    company: 'Synthetische Kasse',
    memberNumber: MEMBER_NUMBER,
    cardNumber: null,
    ikNumber: null,
    tariff: null,
    insuredStatus: 'Mitglied',
    validFrom: null,
    validUntil: '2026-01-31',
    phone: null,
    website: null,
    note: null,
    isPrimary: true,
    expiryStatus: 'expired',
    daysUntilExpiry: -3,
    memberNumberHint: null,
    cardFront: null,
    cardBack: null,
    ...stamp,
    ...over,
  }
}

const insurances = [
  insurance(),
  insurance({
    id: 'i2',
    kind: 'zusatz',
    company: 'Synthetische Zusatz AG',
    memberNumber: 'A123456789',
    isPrimary: false,
    validUntil: '2027-01-10',
    expiryStatus: 'expiring',
    daysUntilExpiry: 30,
    memberNumberHint: 'checksum',
    cardFront: {
      id: 'd1',
      label: 'Synthetisches Kartenfoto',
      mime: 'image/png',
      fileUrl: '/api/v1/documents/d1/file',
      thumbUrl: '/api/v1/documents/d1/pages/1/thumb?width=320',
    },
  }),
]

const careTeam = [
  {
    id: 'c1',
    personId: 'p1',
    providerId: 'pr1',
    role: 'hausarzt',
    note: null,
    since: '2019-03',
    provider: {
      id: 'pr1',
      name: 'Synthetische Hausarztpraxis',
      kind: 'praxis',
      specialty: 'Allgemeinmedizin',
      address: 'Testweg 1',
      phone: '0000 222',
      email: null,
      website: null,
    },
    ...stamp,
  },
]

const passes = [
  { id: 's1', personId: 'p1', kind: 'impfpass', label: null, location: 'Synthetischer Ordner', note: null, document: null, ...stamp },
]

const summary = {
  person: { ...demoPerson },
  purpose: 'emergency',
  generatedAt: '2026-01-01T00:00:00Z',
  sections: [
    { key: 'person', titleKey: 'persons.summary.person', title: 'Person', module: 'persons', order: 0, items: [], emptyText: null },
    {
      key: 'profile',
      titleKey: 'profile:summary.title',
      title: 'Versicherung und Hausarzt',
      module: 'profile',
      order: 3,
      items: [],
      emptyText: null,
    },
    {
      key: 'allergies',
      titleKey: 'allergies:summary.allergies',
      title: 'Allergien',
      module: 'allergies',
      order: 10,
      items: [{ label: 'Synthetikum Alpha', value: 'Synthetischer Ausschlag', detail: null, labelKey: null, tone: 'neutral', sourceRef: null, url: null }],
      emptyText: null,
    },
  ],
}

const person = {
  ...demoPerson,
  bloodGroup: 'A Rh+',
  sexForReference: 'female',
  emergencyContacts: [{ name: 'Synthetischer Kontakt', relation: 'Partner', phone: '0000 111', note: '' }],
}

function routes(overrides: Record<string, (call: { body: unknown }) => unknown> = {}) {
  return {
    'GET /api/v1/persons': () => ({ items: [person], total: 1 }),
    'GET /api/v1/profile/insurances': () => ({ items: insurances, total: insurances.length }),
    'GET /api/v1/profile/care-team': () => ({ items: careTeam, total: careTeam.length }),
    'GET /api/v1/profile/passes': () => ({ items: passes, total: passes.length }),
    'GET /api/v1/summary/*': () => summary,
    ...overrides,
  }
}

describe('profile module', () => {
  it('opens general notes for the active person without inventing a profile entity', async () => {
    const api = installFakeApi(routes())
    renderApp('/profile')
    const basics = (await screen.findByRole('heading', { name: 'Stammdaten' }, { timeout: 10000 })).closest('section')!
    fireEvent.click(within(basics).getByRole('button', { name: 'Notizen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'person' && c.query.get('target_id') === 'p1')).toBe(true))
  })
  it('declares nav before the emergency overview, route and widget', () => {
    expect(profileModule.id).toBe('profile')
    const nav = profileModule.nav?.[0]
    expect(nav).toMatchObject({ to: '/profile', group: 'record', label: 'profile:nav.title' })
    const record = navSections().find((s) => s.group === 'record')!.items.map((i) => i.id)
    expect(record.indexOf('profile')).toBeLessThan(record.indexOf('emergency'))
    expect(profileModule.routes?.map((r) => r.path)).toEqual(['profile'])
    expect(profileModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('renders all sections, expiry badges and publishes a Thea context without numbers', async () => {
    const api = installFakeApi(routes())
    renderApp('/profile')

    expect(await screen.findByRole('heading', { name: 'Persönliche Übersicht' }, { timeout: 10000 })).toBeInTheDocument()
    for (const title of ['Stammdaten', 'Versicherungen und Karten', 'Behandler', 'Ausweise und Pässe – wo liegt was', 'Notfall auf einen Blick']) {
      expect(screen.getByRole('heading', { name: title })).toBeInTheDocument()
    }
    // Stammdaten from the person row, contacts read-only with a link to the emergency overview
    expect(screen.getByText('weiblich')).toBeInTheDocument()
    expect(screen.getAllByText('Synthetischer Kontakt').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'In der Notfallübersicht bearbeiten' })).toHaveAttribute('href', '/emergency')

    // insurances with primary + expiry badges
    expect(await screen.findByText('Synthetische Kasse')).toBeInTheDocument()
    expect(screen.getByText('abgelaufen')).toHaveClass('badge', 'danger')
    expect(screen.getByText('läuft in 30 Tagen ab')).toHaveClass('badge', 'warn')
    expect(screen.getAllByText('Hauptversicherung').length).toBeGreaterThan(0)
    expect(screen.getByText(MEMBER_NUMBER)).toBeInTheDocument()

    // care team and passes
    expect(screen.getByText('Synthetische Hausarztpraxis')).toBeInTheDocument()
    expect(screen.getByText('Impfpass')).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Ordner')).toBeInTheDocument()

    // emergency at a glance: blood group from the person, allergies from the summary contract, own section filtered
    const glance = screen.getByRole('heading', { name: 'Notfall auf einen Blick' }).closest('section')!
    expect(within(glance).getByText('A Rh+')).toBeInTheDocument()
    expect(await within(glance).findByText('Synthetikum Alpha')).toBeInTheDocument()
    expect(within(glance).queryByText('Versicherung und Hausarzt')).not.toBeInTheDocument()

    await waitFor(
      () => {
        const call = [...api.calls]
          .reverse()
          .find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'profile')
        expect((call?.body as { entities: unknown[] } | undefined)?.entities.length).toBe(4)
      },
      { timeout: 10000 },
    )
    const theaBodies = api.calls.filter((c) => c.path === '/api/v1/thea/statements').map((c) => JSON.stringify(c.body))
    expect(theaBodies.some((b) => b.includes('Synthetische Kasse'))).toBe(true)
    expect(theaBodies.some((b) => b.includes(MEMBER_NUMBER) || b.includes('A123456789'))).toBe(false)

    // details in the right sidebar: soft hint for the member number, card photo thumbnail
    fireEvent.click(screen.getByText('Synthetische Zusatz AG'))
    expect(await screen.findByText(/Prüfziffer der Versichertennummer passt nicht/)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Synthetisches Kartenfoto' })).toHaveAttribute('src', '/api/v1/documents/d1/pages/1/thumb?width=320')
  })

  it('creates an insurance with a camelCase body (primary suggested when none exists)', async () => {
    const api = installFakeApi(
      routes({
        'GET /api/v1/profile/insurances': () => ({ items: [], total: 0 }),
        'POST /api/v1/profile/insurances': (call) => insurance({ id: 'i9', ...(call.body as object) }),
      }),
    )
    renderApp('/profile')
    const start = await screen.findAllByRole('button', { name: /Krankenversicherung eintragen/ }, { timeout: 10000 })
    fireEvent.click(start[0])
    const form = await screen.findByRole('form', { name: 'Versicherung erfassen' })
    fireEvent.change(within(form).getByLabelText('Krankenkasse / Versicherer'), { target: { value: 'Neue Synthetische Kasse' } })
    fireEvent.change(within(form).getByLabelText('Versichertennummer'), { target: { value: ' Z990000015 ' } })
    fireEvent.change(within(form).getByLabelText('Gültig bis'), { target: { value: '2029-12-31' } })
    expect(within(form).getByLabelText(/Hauptversicherung/)).toBeChecked()
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))

    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/profile/insurances')).toBeTruthy())
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/profile/insurances')!.body
    expect(body).toMatchObject({
      personId: 'p1',
      kind: 'gkv',
      company: 'Neue Synthetische Kasse',
      memberNumber: 'Z990000015',
      validUntil: '2029-12-31',
      isPrimary: true,
      tariff: null,
      cardFrontDocumentId: null,
    })
  })

  it('adds a care-team entry with a provider created inline through the providers API', async () => {
    const api = installFakeApi(
      routes({
        'GET /api/v1/profile/care-team': () => ({ items: [], total: 0 }),
        'GET /api/v1/providers': () => ({ items: [], total: 0 }),
        'POST /api/v1/providers': (call) => ({ id: 'pr9', kind: 'praxis', ...(call.body as object), ...stamp }),
        'POST /api/v1/profile/care-team': (call) => ({ ...careTeam[0], id: 'c9', ...(call.body as object) }),
      }),
    )
    renderApp('/profile')
    const start = await screen.findAllByRole('button', { name: /Hausarzt eintragen/ }, { timeout: 10000 })
    fireEvent.click(start[0])
    const form = await screen.findByRole('form', { name: 'Behandler hinzufügen' })
    expect(within(form).getByLabelText('Rolle')).toHaveValue('hausarzt')
    fireEvent.click(within(form).getByRole('button', { name: /Neue Praxis \/ Einrichtung anlegen/ }))
    fireEvent.change(within(form).getByLabelText('Name der Praxis / Einrichtung'), { target: { value: 'Neue Synthetische Praxis' } })
    fireEvent.change(within(form).getByLabelText('Telefon'), { target: { value: '0000 999' } })
    fireEvent.change(within(form).getByLabelText(/In Behandlung seit/), { target: { value: '2020' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))

    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/profile/care-team')).toBeTruthy())
    const provider = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/providers')!.body
    expect(provider).toMatchObject({ name: 'Neue Synthetische Praxis', kind: 'praxis', phone: '0000 999', specialty: null })
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/profile/care-team')!.body
    expect(body).toEqual({ personId: 'p1', providerId: 'pr9', role: 'hausarzt', since: '2020', note: null })
  })

  it('shows read-only data without add buttons for a person without write access', async () => {
    installFakeApi(routes({ 'GET /api/v1/persons': () => ({ items: [{ ...person, canWrite: false }], total: 1 }) }))
    renderApp('/profile')
    expect(await screen.findByText('Synthetische Kasse', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Hinzufügen' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Bearbeiten' })).not.toBeInTheDocument()
  })
})

describe('profile helpers', () => {
  it('renders expiry badges by status', () => {
    const client = createQueryClient()
    const wrap = (status: 'expired' | 'expiring' | 'valid' | null, days: number | null) =>
      render(
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <ExpiryBadge insurance={{ expiryStatus: status, daysUntilExpiry: days }} />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    expect(wrap('expiring', 0).container.textContent).toBe('läuft heute ab')
    expect(wrap('expiring', 1).container.textContent).toBe('läuft in 1 Tag ab')
    expect(wrap('valid', 300).container.textContent).toBe('')
    expect(wrap(null, null).container.textContent).toBe('')
  })

  it('links only safe websites and phone numbers', () => {
    expect(safeWebsite('kasse.invalid')).toBe('https://kasse.invalid')
    expect(safeWebsite('https://kasse.invalid/x')).toBe('https://kasse.invalid/x')
    expect(safeWebsite('javascript:alert(1)')).toBeNull()
    expect(telHref('0000 / 111-22')).toBe('tel:000011122')
    expect(telHref('x')).toBeNull()
  })
})
