/** Immunizations page: vaccination record, disease view, details, form and widget. Synthetic data. */
import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { createQueryClient } from '@/core/api'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { listImmunizations } from './api'
import { ImmunizationsWidget } from './ImmunizationsWidget'
import immunizationsModule from './index'

const T = { timeout: 10000 }

const entryBase = {
  personId: 'p1',
  productId: null,
  productName: null,
  targets: [],
  targetNames: [],
  batch: null,
  doseNumber: null,
  providerId: null,
  providerName: null,
  providerText: null,
  note: null,
  origin: 'manual',
  sources: [],
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

const entries = [
  {
    ...entryBase,
    id: 'e1',
    administeredOn: '2015-03-12',
    vaccineName: 'Boostrix',
    productId: 'tdap',
    productName: 'Tdap-Impfstoff',
    targets: ['tetanus', 'diphtheria', 'pertussis'],
    targetNames: ['Tetanus', 'Diphtherie', 'Pertussis (Keuchhusten)'],
    batch: 'SYN123X',
    providerText: 'Synthetische Praxis',
    sources: [{ type: 'document', id: 'd1', label: 'Impfbuch synthetisch' }],
  },
  { ...entryBase, id: 'e2', administeredOn: '2020-06-01', vaccineName: 'Unbekannter Impfstoff', doseNumber: 2 },
]

const source = 'STIKO-Empfehlungen 2026 (synthetischer Test)'
const sourceUrl = 'https://example.org/stiko'
const ruleBase = {
  windowEnd: null,
  lastDoseId: null,
  dosesCounted: 0,
  dosesRequired: null,
  intervalYears: 0,
  intervalMonths: 0,
  ageMin: null,
  ageMax: null,
  notes: null,
  source,
  sourceUrl,
  needsReview: false,
}
const tdRule = {
  ...ruleBase,
  ruleId: 'td_booster',
  names: { de: 'Td-Auffrischung', en: 'Td booster' },
  kind: 'booster',
  status: 'due',
  dueOn: '2025-03-12',
  lastDoseId: 'e1',
  dosesCounted: 1,
  intervalYears: 10,
  ageMin: 18,
  notes: { de: 'Nächste einmalig als Tdap.', en: 'Next once as Tdap.' },
}
const hpvRule = {
  ...ruleBase,
  ruleId: 'hpv_9_14',
  names: { de: 'HPV-Impfung', en: 'HPV vaccination' },
  kind: 'window',
  status: 'open',
  dueOn: '2025-03-21',
  windowEnd: '2031-03-20',
  dosesRequired: 2,
  ageMin: 9,
  ageMax: 14,
  needsReview: true,
}

const overview = {
  personId: 'p1',
  today: '2026-12-03',
  catalogLoaded: true,
  birthDateKnown: true,
  dueCount: 2,
  targets: [
    {
      targetId: 'tetanus',
      names: { de: 'Tetanus', en: 'Tetanus' },
      doses: [{ id: 'e1', administeredOn: '2015-03-12', vaccineName: 'Boostrix', doseNumber: null }],
      lastDoseOn: '2015-03-12',
      rules: [tdRule],
    },
    {
      targetId: 'hpv',
      names: { de: 'Humane Papillomviren (HPV)', en: 'Human papillomavirus (HPV)' },
      doses: [],
      lastDoseOn: null,
      rules: [hpvRule],
    },
    {
      targetId: '_unassigned',
      names: { de: 'Ohne Zuordnung', en: 'Not assigned' },
      doses: [{ id: 'e2', administeredOn: '2020-06-01', vaccineName: 'Unbekannter Impfstoff', doseNumber: 2 }],
      lastDoseOn: '2020-06-01',
      rules: [],
    },
  ],
}

const catalog = {
  loaded: true,
  sources: [source],
  dueSoonDays: 60,
  targets: [
    { id: 'tetanus', names: { de: 'Tetanus', en: 'Tetanus' }, aliases: [] },
    { id: 'diphtheria', names: { de: 'Diphtherie', en: 'Diphtheria' }, aliases: [] },
    { id: 'pertussis', names: { de: 'Pertussis (Keuchhusten)', en: 'Pertussis' }, aliases: [] },
    { id: 'hpv', names: { de: 'HPV', en: 'HPV' }, aliases: [] },
  ],
  products: [
    { id: 'tdap', names: { de: 'Tdap-Impfstoff', en: 'Tdap vaccine' }, aliases: ['Boostrix', 'Covaxis'], targets: ['tetanus', 'diphtheria', 'pertussis'] },
  ],
  rules: [],
}

function fake(overrides: Record<string, (call: FakeCall) => unknown> = {}) {
  return installFakeApi({
    'GET /api/v1/immunizations': () => ({ items: [...entries].reverse(), total: entries.length }),
    'GET /api/v1/immunizations/overview': () => overview,
    'GET /api/v1/immunizations/catalog': () => catalog,
    'GET /api/v1/providers': () => ({ items: [], total: 0 }),
    'GET /api/v1/documents': () => ({ items: [], total: 0 }),
    'GET /api/v1/notes': () => ({ items: [], total: 0 }),
    ...overrides,
  })
}

describe('immunizations module', () => {
  it('loads recorded vaccinations past the first API page', async () => {
    const firstPage = Array.from({ length: 2000 }, (_, index) => ({ ...entries[0], id: `page-one-${index}` }))
    const allEntries = [...firstPage, entries[1]]
    const api = fake({
      'GET /api/v1/immunizations': ({ query }) => {
        const offset = Number(query.get('offset'))
        return { items: allEntries.slice(offset, offset + Number(query.get('limit'))), total: allEntries.length }
      },
    })

    await expect(listImmunizations('p1')).resolves.toEqual({ items: allEntries, total: allEntries.length })
    expect(api.calls.map(({ query }) => query.get('offset'))).toEqual(['0', '2000'])
  })

  it('declares nav, lazy routes, quick capture, reviewer and widget', () => {
    expect(immunizationsModule.id).toBe('immunizations')
    expect(immunizationsModule.nav?.[0]).toMatchObject({ group: 'record', icon: 'shield', order: 40 })
    expect(immunizationsModule.routes?.map((r) => r.path)).toEqual(['immunizations', 'immunizations/:immunizationId'])
    expect(immunizationsModule.quickCapture?.[0]).toMatchObject({ id: 'immunization', to: '/immunizations?new=1' })
    expect(immunizationsModule.captureReviewers?.[0].kind).toBe('immunizations.impfbuch_page')
    expect(immunizationsModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('renders the disease view with catalog status, review badge and source', async () => {
    const api = fake()
    const user = userEvent.setup()
    renderApp('/immunizations')
    await user.click(await screen.findByRole('button', { name: 'Nach Krankheit' }, T))
    const tetanus = await screen.findByRole('region', { name: 'Tetanus' }, T)
    expect(within(tetanus).getByText('Td-Auffrischung laut Katalog')).toBeInTheDocument()
    const due = within(tetanus).getByText('fällig seit 03/2025')
    expect(due).toHaveClass('badge', 'warn')
    expect(due).not.toHaveClass('danger')
    expect(within(tetanus).getByText(/zuletzt 12\.03\.2015/)).toBeInTheDocument()
    const link = within(tetanus).getByRole('link', { name: source })
    expect(link).toHaveAttribute('href', sourceUrl)
    expect(link).toHaveAttribute('rel', 'noreferrer')
    expect(within(tetanus).queryByText('Regel ungeprüft')).not.toBeInTheDocument()

    const hpv = screen.getByRole('region', { name: 'Humane Papillomviren (HPV)' })
    expect(within(hpv).getByText('offen (0/2, Alter 9–14 J.)')).toHaveClass('badge', 'warn')
    expect(within(hpv).getByText('Regel ungeprüft')).toHaveClass('badge', 'neutral')
    const unassigned = screen.getByRole('region', { name: 'Ohne Zuordnung' })
    expect(within(unassigned).getByText(/keiner Krankheit zugeordnet/)).toBeInTheDocument()
    expect(screen.getByText(/berücksichtigt ausgewählte STIKO-Regeln/)).toBeInTheDocument()

    expect(screen.queryByRole('region', { name: 'Diphtherie' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Alle Katalogziele' }))
    const unrecorded = await screen.findByRole('region', { name: 'Diphtherie' })
    expect(within(unrecorded).getByText('Kein Eintrag')).toBeInTheDocument()
    expect(within(unrecorded).getByText('Keine Regel ausgewertet.')).toBeInTheDocument()

    await waitFor(
      () => {
        const call = api.calls.find(
          (c) => c.path === '/api/v1/thea/statements'
            && (c.body as { module: string }).module === 'immunizations'
            && (c.body as { screen: string }).screen === 'overview',
        )
        expect(call).toBeTruthy()
        expect(call!.body).toMatchObject({ screen: 'overview', personId: 'p1' })
        expect((call!.body as { entities: unknown[] }).entities).toHaveLength(2)
      },
      { timeout: 10000 },
    )
  })

  it('shows banners when the catalog or the birth date is missing', async () => {
    const user = userEvent.setup()
    fake({ 'GET /api/v1/immunizations/overview': () => ({ ...overview, catalogLoaded: false, targets: [] }) })
    const first = renderApp('/immunizations')
    await user.click(await screen.findByRole('button', { name: 'Nach Krankheit' }, T))
    expect(await screen.findByText(/Impfkatalog ist nicht geladen/, {}, T)).toBeInTheDocument()
    first.unmount()
    fake({ 'GET /api/v1/immunizations/overview': () => ({ ...overview, birthDateKnown: false }) })
    renderApp('/immunizations')
    await user.click(await screen.findByRole('button', { name: 'Nach Krankheit' }, T))
    expect(await screen.findByText(/Geburtsdatum in den Personendaten ergänzen/, {}, T)).toBeInTheDocument()
  })

  it('expands doses, selects a dose and shows disease details', async () => {
    fake()
    const user = userEvent.setup()
    renderApp('/immunizations')
    await user.click(await screen.findByRole('button', { name: 'Nach Krankheit' }, T))
    const tetanus = await screen.findByRole('region', { name: 'Tetanus' }, T)
    await user.click(within(tetanus).getByRole('button', { name: 'Tetanus' }))
    const details = await screen.findByRole('region', { name: 'Td-Auffrischung' })
    expect(within(details).getByText('alle 10 Jahre')).toBeInTheDocument()
    expect(within(details).getByText('Nächste einmalig als Tdap.')).toBeInTheDocument()
    expect(within(details).getByText('ab 18 J.')).toBeInTheDocument()
    // the selected disease shows its doses; clicking one opens the entry
    expect(within(tetanus).getByRole('list', { name: 'Dokumentierte Impfungen, neueste zuerst' })).toBeVisible()
    const dose = within(tetanus).getByRole('button', { name: /Boostrix/ })
    await user.click(dose)
    expect(await screen.findByRole('heading', { name: 'Boostrix' })).toBeInTheDocument()
    expect(screen.getByText('Tdap-Impfstoff')).toBeInTheDocument()
  })

  it('opens the chronological record, filters and shows a combination vaccine once', async () => {
    fake()
    const user = userEvent.setup()
    renderApp('/immunizations')
    const record = await screen.findByRole('region', { name: 'Impfpass' }, T)
    expect(screen.queryByRole('tab', { name: 'Details' })).not.toBeInTheDocument()
    expect(within(record).getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(['2020', '2015'])
    expect(within(record).getAllByRole('button', { name: /Boostrix/ })).toHaveLength(1)
    const boostrix = within(record).getByRole('button', { name: /Boostrix/ })
    expect(within(boostrix).getByText('SYN123X')).toHaveClass('mono')
    expect(within(boostrix).getByText('Tetanus, Diphtherie, Pertussis (Keuchhusten)')).toBeInTheDocument()
    expect(within(boostrix).getByText('1 Beleg verknüpft')).toBeInTheDocument()
    expect(within(record).getByText('Krankheit nicht zugeordnet')).toBeInTheDocument()
    await user.type(screen.getByRole('textbox', { name: 'Impfstoff, Charge oder Krankheit suchen' }), 'unbekannt')
    expect(screen.queryByText('SYN123X')).not.toBeInTheDocument()
    await user.clear(screen.getByRole('textbox', { name: 'Impfstoff, Charge oder Krankheit suchen' }))
    await user.click(within(record).getByRole('button', { name: /Boostrix/ }))
    expect(await screen.findByRole('heading', { name: 'Boostrix' })).toBeInTheDocument()
    expect(within(record).getByRole('button', { name: /Boostrix/ })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByRole('link', { name: 'Impfbuch synthetisch' })).toHaveAttribute('href', '/documents/d1')
  })

  it('selects the entry from a deep link', async () => {
    fake()
    renderApp('/immunizations/e2')
    expect(await screen.findByRole('heading', { name: 'Unbekannter Impfstoff' }, T)).toBeInTheDocument()
    expect(screen.getAllByText('nicht im Katalog').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: /Unbekannter Impfstoff/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('creates an entry with targets preselected from the catalog product', async () => {
    const api = fake({
      'GET /api/v1/immunizations': () => ({ items: [], total: 0 }),
      'GET /api/v1/immunizations/overview': () => ({ ...overview, targets: [], dueCount: 0 }),
      'POST /api/v1/immunizations': (call) => ({ ...entryBase, ...(call.body as object), id: 'e9' }),
    })
    const user = userEvent.setup()
    renderApp('/immunizations?new=1')
    const date = await screen.findByLabelText('Datum', {}, T)
    fireEvent.change(date, { target: { value: '2026-11-20' } })
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/immunizations/catalog')).toBe(true))
    await screen.findByRole('checkbox', { name: 'Tetanus' })
    await user.type(screen.getByLabelText('Impfstoff'), 'boostrix')
    expect(screen.getByText('Im Katalog: Tdap-Impfstoff')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Tetanus' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'Pertussis (Keuchhusten)' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'HPV' })).not.toBeChecked()
    await user.type(screen.getByLabelText('Ch.-B.'), 'SYN777')
    await user.type(screen.getByLabelText('Dosis'), '1')
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/immunizations')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/immunizations')!
    expect(post.body).toEqual({
      personId: 'p1',
      administeredOn: '2026-11-20',
      vaccineName: 'boostrix',
      productId: 'tdap',
      targets: ['tetanus', 'diphtheria', 'pertussis'],
      batch: 'SYN777',
      doseNumber: 1,
      providerId: null,
      providerText: null,
      note: null,
      sourceDocumentId: null,
    })
  })

  it('edits targets by hand and deletes an entry', async () => {
    const api = fake({
      'PATCH /api/v1/immunizations/e2': (call) => ({ ...entries[1], ...(call.body as object) }),
      'DELETE /api/v1/immunizations/e2': () => new Response(null, { status: 204 }),
    })
    const user = userEvent.setup()
    renderApp('/immunizations/e2')
    await screen.findByRole('heading', { name: 'Unbekannter Impfstoff' }, T)
    await user.click(screen.getByRole('button', { name: 'Bearbeiten' }))
    await user.click(await screen.findByRole('checkbox', { name: 'HPV' }))
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(api.calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({
      targets: ['hpv'],
      productId: null,
      doseNumber: 2,
      administeredOn: '2020-06-01',
    })
    await user.click(await screen.findByRole('button', { name: 'Löschen' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Löschen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE')).toBe(true))
  })
})

describe('ImmunizationsWidget', () => {
  function renderWidget(personId: string | null) {
    render(
      <QueryClientProvider client={createQueryClient()}>
        <MemoryRouter>
          <ImmunizationsWidget personId={personId} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('shows the number of due or open catalog rules', async () => {
    fake()
    renderWidget('p1')
    expect(await screen.findByText('2 Katalogregeln fällig oder offen')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Zum Impfbuch' })).toHaveAttribute('href', '/immunizations')
  })

  it('says nothing is due and asks for a person in the family view', async () => {
    fake({ 'GET /api/v1/immunizations/overview': () => ({ ...overview, dueCount: 0 }) })
    renderWidget('p1')
    expect(await screen.findByText('Nichts fällig laut Katalog.')).toBeInTheDocument()
  })

  it('asks for a person without one', () => {
    fake()
    renderWidget(null)
    expect(screen.getByText(/Wähle eine Person/)).toBeInTheDocument()
  })
})
