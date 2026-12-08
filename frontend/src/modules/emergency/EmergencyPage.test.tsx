/** Emergency module pages with a fake backend. Synthetic data only. */
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { demoPerson, installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import emergencyModule from './index'
import { clearAll, ENABLED_KEY, enable, loadSnapshot, saveSnapshot } from './offline'
import type { Summary } from './api'

const summary: Summary = {
  person: { id: 'p1', displayName: 'Demo Kind', birthDate: '2018-05-01', bloodGroup: 'A Rh+', color: 'person-2', emergencyContacts: [] },
  purpose: 'emergency',
  generatedAt: '2026-11-30T09:15:00Z',
  sections: [
    {
      key: 'person',
      titleKey: 'persons.summary.person',
      title: 'Person',
      module: 'persons',
      order: 0,
      emptyText: null,
      items: [
        { label: 'Geburtsdatum', labelKey: 'persons.fields.birthDate', value: '2018-05-01', detail: null, tone: 'neutral', sourceRef: { type: 'person', id: 'p1', label: 'Demo Kind' }, url: '/persons' },
        { label: 'Blutgruppe', labelKey: 'persons.fields.bloodGroup', value: 'A Rh+', detail: null, tone: 'neutral', sourceRef: null, url: null },
      ],
    },
    {
      key: 'fake_allergies',
      titleKey: 'fakemod:summary.unknown',
      title: 'Synthetische Allergien',
      module: 'fakemod',
      order: 10,
      emptyText: null,
      items: [{ label: 'Testsubstanz', labelKey: null, value: 'Ausschlag', detail: 'selbst beobachtet', tone: 'neutral', sourceRef: { type: 'mystery', id: 'x1', label: '' }, url: null }],
    },
    {
      key: 'conditions_active',
      titleKey: 'fakemod:summary.conditions',
      title: 'Aktive Diagnosen (synthetisch)',
      module: 'conditions',
      order: 20,
      emptyText: null,
      items: [{ label: 'Synthetische Diagnose', labelKey: null, value: 'X00.0', detail: null, tone: 'beachten', sourceRef: { type: 'condition', id: 'c1', label: '' }, url: null }],
    },
    { key: 'empty', titleKey: 'fakemod:summary.empty', title: 'Leerer Abschnitt', module: 'fakemod', order: 30, emptyText: 'Nichts erfasst (synthetisch)', items: [] },
  ],
}

const emptyProfile = {
  id: null,
  personId: 'p1',
  exists: false,
  bloodGroup: null,
  bloodGroupSource: null,
  emergencyContacts: [],
  organDonation: null,
  organDonationDetail: null,
  organDonationLocation: null,
  implants: [],
  directives: null,
  notes: null,
  updatedAt: null,
}

function fakeApi(overrides: Record<string, (call: FakeCall) => unknown> = {}) {
  return installFakeApi({
    'GET /api/v1/summary/p1': () => summary,
    'GET /api/v1/emergency/profiles/p1': () => emptyProfile,
    'PUT /api/v1/emergency/profiles/p1': (call) => ({ ...emptyProfile, ...(call.body as object), id: 'e1', exists: true }),
    ...overrides,
  })
}

beforeEach(async () => {
  await clearAll()
})

afterEach(async () => {
  await clearAll()
})

describe('emergency module', () => {
  it('declares nav, routes and the quick capture tile', () => {
    expect(emergencyModule.id).toBe('emergency')
    expect(emergencyModule.routes?.map((r) => r.path)).toEqual(['emergency', 'emergency/print'])
    expect(emergencyModule.nav?.[0]).toMatchObject({ group: 'record', icon: 'alert' })
    expect(emergencyModule.quickCapture?.[0].to).toBe('/emergency')
  })

  it('renders summary sections of all modules generically and publishes the Thea context', async () => {
    const api = fakeApi()
    renderApp('/emergency')
    expect(await screen.findByText('Synthetische Allergien', {}, { timeout: 10000 })).toBeInTheDocument()
    // dotted key of the persons core: "persons.summary.person" -> fallback title, "persons.fields.bloodGroup" -> translated
    const person = screen.getByRole('region', { name: 'Person' })
    expect(within(person).getByText('Blutgruppe')).toBeInTheDocument()
    expect(within(person).getByText('01.05.2018')).toBeInTheDocument()
    expect(screen.getByText('Synthetische Diagnose').closest('a')).toHaveAttribute('href', '/conditions/c1')
    expect(screen.getByText('Synthetische Diagnose').closest('li')).toHaveClass('emg-item', 'is-beachten')
    expect(screen.getByText('Testsubstanz').closest('a')).toBeNull() // unknown entity type -> no link
    expect(screen.getByText('Nichts erfasst (synthetisch)')).toBeInTheDocument()
    await waitFor(
      () =>
        expect(
          api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'emergency'),
        ).toBeTruthy(),
      { timeout: 10000 },
    )
    expect(api.calls.find((c) => c.path === '/api/v1/summary/p1')?.query.get('purpose')).toBe('emergency')
  })

  it('saves the edit form with the expected body', async () => {
    const api = fakeApi()
    const user = userEvent.setup()
    renderApp('/emergency')
    const bloodGroup = await screen.findByLabelText('Blutgruppe (wie eingetragen)', {}, { timeout: 10000 })
    await user.type(bloodGroup, '0 Rh-')
    await user.type(screen.getByLabelText('Nachweis'), 'Blutspendeausweis (synthetisch)')
    await user.click(screen.getByRole('button', { name: 'Kontakt hinzufügen' }))
    await user.type(screen.getByLabelText('Name'), 'Kontakt Synthetisch')
    await user.type(screen.getByLabelText('Telefon'), '0000 111')
    await user.selectOptions(screen.getByLabelText('Erklärung'), 'yes_except')
    await user.click(screen.getByRole('button', { name: 'Implantat hinzufügen' }))
    await user.type(screen.getByLabelText('Implantat'), 'Synthetisches Implantat')
    await user.type(screen.getByLabelText('Eingesetzt'), '2020-03')
    await user.click(screen.getByLabelText('Implantatpass vorhanden'))
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PUT')).toBeTruthy())
    const body = api.calls.find((c) => c.method === 'PUT')?.body
    expect(body).toEqual({
      bloodGroup: '0 Rh-',
      bloodGroupSource: 'Blutspendeausweis (synthetisch)',
      emergencyContacts: [{ name: 'Kontakt Synthetisch', relation: '', phone: '0000 111', note: '' }],
      organDonation: 'yes_except',
      organDonationDetail: null,
      organDonationLocation: null,
      implants: [{ name: 'Synthetisches Implantat', bodySite: null, implantedOn: '2020-03', passport: true, mriInfo: null, note: null }],
      directives: null,
      notes: null,
    })
  })

  it('renders the print page with a print button and without Thea statements', async () => {
    const api = fakeApi({
      'POST /api/v1/thea/statements': () => ({
        statements: [{ id: 's1', kind: 'hinweis', tone: 'neutral', text: 'Blutgruppe fehlt.', sources: [], origin: 'regel', target: null, actions: [], module: 'emergency' }],
        dataVersion: 1,
        ai: { state: 'off', jobId: null },
      }),
    })
    const print = vi.spyOn(window, 'print').mockImplementation(() => undefined)
    renderApp('/emergency/print')
    expect(await screen.findByRole('heading', { name: 'Notfallübersicht – Demo Kind' }, { timeout: 10000 })).toBeInTheDocument()
    expect(await screen.findByText('Synthetische Allergien')).toBeInTheDocument()
    expect(screen.getByText('Synthetische Diagnose').closest('a')).toBeNull() // no links on paper
    fireEvent.click(screen.getByRole('button', { name: 'Drucken' }))
    expect(print).toHaveBeenCalled()
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/api/v1/thea/statements' && (c.body as { screen: string }).screen === 'print')).toBe(true),
    )
    expect(document.querySelector('.emg-print')?.textContent).not.toContain('Blutgruppe fehlt.')
  })
})

describe('emergency offline copy', () => {
  it('stores a snapshot when enabled and deletes it when disabled', async () => {
    fakeApi()
    const user = userEvent.setup()
    renderApp('/emergency')
    await screen.findByText('Synthetische Allergien', {}, { timeout: 10000 })
    const toggle = screen.getByLabelText('Offline auf diesem Gerät speichern')
    expect(screen.getByText(/unverschlüsselt im Speicher dieses Browsers/)).toBeInTheDocument()
    await user.click(toggle)
    await waitFor(async () => expect((await loadSnapshot('p1'))?.summary.generatedAt).toBe(summary.generatedAt))
    expect(localStorage.getItem(ENABLED_KEY)).toBe(JSON.stringify(['p1']))
    expect(await screen.findByText(/Auf diesem Gerät gespeichert, Stand:/)).toBeInTheDocument()
    await user.click(toggle)
    await waitFor(async () => expect(await loadSnapshot('p1')).toBeNull())
    expect(localStorage.getItem(ENABLED_KEY)).toBeNull()
  })

  it('shows the snapshot with a sober banner when the server is unreachable', async () => {
    await enable('p1', null)
    await saveSnapshot('p1', summary, '2026-11-29T08:00:00Z')
    fakeApi({
      'GET /api/v1/summary/p1': () => {
        throw new TypeError('Failed to fetch')
      },
    })
    renderApp('/emergency')
    expect(await screen.findByText('Synthetische Allergien', {}, { timeout: 10000 })).toBeInTheDocument()
    const banner = screen.getByText(/Keine Verbindung zum Server/)
    expect(banner.closest('.note-strip')).not.toHaveClass('error')
    expect(banner.textContent).toContain('29.11.2026')
  })

  it('does not use a snapshot of a person that is not enabled', async () => {
    await saveSnapshot('p1', summary)
    fakeApi({
      'GET /api/v1/summary/p1': () => {
        throw new TypeError('Failed to fetch')
      },
    })
    renderApp('/emergency')
    expect(await screen.findByText('Die Notfallübersicht konnte nicht geladen werden.', {}, { timeout: 10000 })).toBeInTheDocument()
  })

  it('keeps the demo person fixture in sync', () => {
    expect(demoPerson.id).toBe('p1')
  })
})
