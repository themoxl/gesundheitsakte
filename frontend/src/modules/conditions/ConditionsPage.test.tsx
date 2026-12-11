/** Conditions page: list + detail, filters, deep link, create form, ICD autocomplete, settings. Synthetic data. */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { makeOverview } from '@/core/body/figure/overview.fixture'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import conditionsModule from './index'

const base = {
  personId: 'p1',
  providerId: null,
  providerName: null,
  providerText: null,
  note: null,
  origin: 'manual',
  resolved: null,
  recordedOn: null,
  icd10Code: null,
  icd10Title: null,
  sources: [],
  statusChangedAt: '2026-01-01T00:00:00Z',
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

const rows = [
  {
    ...base,
    id: 'c1',
    displayText: 'Asthma (synthetisch)',
    icd10Code: 'J45.0 G',
    icd10Title: 'Synthetischer Titel J45.0',
    status: 'active',
    onset: '2019-03',
    providerText: 'Synthetische Praxis',
    sources: [{ type: 'document', id: 'd1', label: 'Arztbrief synthetisch' }],
  },
  { ...base, id: 'c2', displayText: 'Verdacht synthetisch', status: 'suspected', onset: '2021', recordedOn: '2025-01-10' },
  { ...base, id: 'c3', displayText: 'Ausgeheilt synthetisch', status: 'resolved', onset: '2018-05-02' },
]

const icdStatus = { count: 5, version: '2099', sourceFormat: 'claml', importedAt: '2026-11-01T10:00:00Z' }

function fake(overrides: Record<string, (call: FakeCall) => unknown> = {}) {
  return installFakeApi({
    'GET /api/v1/conditions': () => ({ items: rows, total: rows.length }),
    'GET /api/v1/conditions/icd10gm/status': () => icdStatus,
    'GET /api/v1/conditions/icd10gm': () => [{ code: 'J45.0', title: 'Synthetischer Titel', terminal: true, version: '2099' }],
    'GET /api/v1/providers': () => ({ items: [], total: 0 }),
    'GET /api/v1/documents': () => ({ items: [], total: 0 }),
    'GET /api/v1/notes': () => ({ items: [], total: 0 }),
    ...overrides,
  })
}

const T = { timeout: 10000 }

describe('conditions module', () => {
  it('declares nav, lazy routes, reviewer and settings panel', () => {
    expect(conditionsModule.id).toBe('conditions')
    expect(conditionsModule.nav?.[0]).toMatchObject({ group: 'record', icon: 'stethoscope', order: 10 })
    expect(conditionsModule.routes?.map((r) => r.path)).toEqual(['conditions', 'conditions/:conditionId'])
    expect(conditionsModule.captureReviewers?.[0].kind).toBe('conditions.arztbrief')
    expect(conditionsModule.settingsPanels?.[0].component).toBeTypeOf('function')
  })

  it('lists conditions with partial dates and publishes the Thea context', async () => {
    const api = fake()
    renderApp('/conditions')
    expect(await screen.findByText('Asthma (synthetisch)', {}, T)).toBeInTheDocument()
    expect(screen.getByText('03/2019')).toBeInTheDocument()
    expect(screen.getByText('2021')).toBeInTheDocument()
    expect(screen.getByText('02.05.2018')).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Titel J45.0')).toBeInTheDocument()
    expect(screen.getByText('J45.0 G')).toHaveClass('mono')
    await waitFor(
      () => {
        const call = api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'conditions')
        expect(call).toBeTruthy()
        expect((call!.body as { entities: unknown[] }).entities).toHaveLength(3)
      },
      { timeout: 10000 },
    )
  })

  it('filters by status chip and search', async () => {
    fake()
    const user = userEvent.setup()
    renderApp('/conditions')
    await screen.findByText('Asthma (synthetisch)', {}, T)
    await user.click(screen.getByRole('button', { name: /Verdacht laut Befund/ }))
    expect(screen.queryByText('Asthma (synthetisch)')).not.toBeInTheDocument()
    expect(screen.getByText('Verdacht synthetisch')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Alle/ }))
    await user.type(screen.getByRole('textbox', { name: 'Diagnose oder Code suchen' }), 'j45')
    expect(screen.getByText('Asthma (synthetisch)')).toBeInTheDocument()
    expect(screen.queryByText('Verdacht synthetisch')).not.toBeInTheDocument()
  })

  it('shows details, source and notes for the clicked row', async () => {
    fake()
    const user = userEvent.setup()
    renderApp('/conditions')
    await user.click(await screen.findByText('Asthma (synthetisch)', {}, T))
    const heading = await screen.findByRole('heading', { name: 'Asthma (synthetisch)' })
    const details = heading.closest('.cond-details') as HTMLElement
    expect(within(details).getByText(/laut ICD-10-GM 2099/)).toBeInTheDocument()
    expect(within(details).getByText('Synthetische Praxis')).toBeInTheDocument()
    expect(screen.getAllByText('Asthma (synthetisch)')[0].closest('tr')).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByRole('link', { name: 'Arztbrief synthetisch' })).toHaveAttribute('href', '/documents/d1')
  })

  it('selects the row from a deep link', async () => {
    fake()
    renderApp('/conditions/c2')
    expect(await screen.findByRole('heading', { name: 'Verdacht synthetisch' }, T)).toBeInTheDocument()
    expect(screen.getByText('10.01.2025')).toBeInTheDocument()
    expect(screen.getAllByText('Verdacht synthetisch')[0].closest('tr')).toHaveAttribute('aria-selected', 'true')
  })

  it('creates a condition with a camelCase body', async () => {
    const api = fake({
      'GET /api/v1/conditions': () => ({ items: [], total: 0 }),
      'POST /api/v1/conditions': (call) => ({ ...base, ...(call.body as object), id: 'c9', sources: [] }),
    })
    const user = userEvent.setup()
    renderApp('/conditions?new=1')
    await user.type(await screen.findByLabelText('Diagnose', {}, T), 'Neue synthetische Diagnose')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'suspected')
    await user.type(screen.getByLabelText('Beginn'), '03.2019')
    // A name that is not a facility of the record stays free text of this diagnosis.
    await user.type(screen.getByRole('combobox', { name: 'Arzt / Einrichtung' }), 'Synthetische Klinik')
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/conditions')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/conditions')!
    expect(post.body).toEqual({
      personId: 'p1',
      displayText: 'Neue synthetische Diagnose',
      icd10Code: null,
      status: 'suspected',
      onset: '03.2019',
      resolved: null,
      recordedOn: null,
      providerId: null,
      providerText: 'Synthetische Klinik',
      note: null,
      sourceDocumentId: null,
    })
  })

  it('picks an ICD-10-GM suggestion and fills an empty display text', async () => {
    const api = fake({ 'GET /api/v1/conditions': () => ({ items: [], total: 0 }) })
    const user = userEvent.setup()
    renderApp('/conditions?new=1')
    const code = await screen.findByRole('combobox', { name: 'ICD-10-GM-Code' }, T)
    await user.type(code, 'J45')
    const option = await screen.findByRole('option', { name: /Synthetischer Titel/ })
    expect(api.calls.find((c) => c.path === '/api/v1/conditions/icd10gm')?.query.get('q')).toBe('J45')
    await user.keyboard('{ArrowDown}')
    expect(code).toHaveAttribute('aria-activedescendant', option.id)
    await user.keyboard('{Enter}')
    expect(code).toHaveValue('J45.0')
    expect(screen.getByLabelText('Diagnose')).toHaveValue('Synthetischer Titel')
    expect(screen.queryByRole('option', { name: /Synthetischer Titel/ })).not.toBeInTheDocument()
    // the code stays free text ("as printed")
    await user.type(code, ' G')
    expect(code).toHaveValue('J45.0 G')
  })

  it('edits, links a source document and deletes', async () => {
    const api = fake({
      'GET /api/v1/documents': () => ({
        items: [{ id: 'd7', title: 'Synthetischer Befund', originalFilename: 'befund.pdf', documentDate: '2025-01-10' }],
        total: 1,
      }),
      'PATCH /api/v1/conditions/c2': (call) => ({ ...rows[1], ...(call.body as object) }),
      'POST /api/v1/conditions/c2/sources': () => rows[1],
      'DELETE /api/v1/conditions/c2': () => new Response(null, { status: 204 }),
    })
    const user = userEvent.setup()
    renderApp('/conditions/c2')
    await screen.findByRole('heading', { name: 'Verdacht synthetisch' }, T)
    await user.click(screen.getByRole('button', { name: 'Bearbeiten' }))
    expect(await screen.findByLabelText('Diagnose')).toHaveValue('Verdacht synthetisch')
    expect(screen.getByLabelText('Beginn')).toHaveValue('2021')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Status' }), 'excluded')
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(api.calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ status: 'excluded', onset: '2021', recordedOn: '2025-01-10' })

    await user.click(await screen.findByRole('tab', { name: 'Quelle' }))
    await user.selectOptions(await screen.findByLabelText('Dokument verknüpfen'), 'd7')
    await user.click(screen.getByRole('button', { name: 'Verknüpfen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/conditions/c2/sources')).toBe(true))
    expect(api.calls.find((c) => c.path === '/api/v1/conditions/c2/sources')!.body).toEqual({ documentId: 'd7' })

    await user.click(screen.getByRole('tab', { name: 'Details' }))
    await user.click(screen.getByRole('button', { name: 'Löschen' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Löschen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/conditions/c2')).toBe(true))
  })

  it('shows the ICD-10-GM import status in settings', async () => {
    fake()
    renderApp('/settings?tab=module-conditions')
    expect(await screen.findByText('2099', {}, T)).toBeInTheDocument()
    expect(screen.getByText('ClaML (XML)')).toBeInTheDocument()
    expect(screen.getByText('importiert')).toBeInTheDocument()
    expect(screen.getByText(/app import-icd10gm <Datei>/)).toBeInTheDocument()
  })

  it('narrows the list to a body part with the body filter and keeps it while a row is chosen', async () => {
    const api = fake({
      'GET /api/v1/body/overview': () => makeOverview({ knee: [0, 1] }),
      'GET /api/v1/body/refs': () => ({ ids: ['c2'] }),
    })
    const { router } = renderApp('/conditions?body=knee&side=right')
    expect(await screen.findByText('Verdacht synthetisch', {}, T)).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Asthma (synthetisch)')).not.toBeInTheDocument())
    expect(screen.queryByText('Ausgeheilt synthetisch')).not.toBeInTheDocument()
    const asked = api.calls.find((c) => c.path === '/api/v1/body/refs')!.query
    expect(Object.fromEntries(asked)).toEqual({ person_id: 'p1', ref_type: 'condition', body_area: 'knee', body_side: 'right' })
    expect(api.calls.find((c) => c.path === '/api/v1/body/overview')!.query.get('ref_type')).toBe('condition')

    await userEvent.click(screen.getByText('Verdacht synthetisch'))
    expect(router.state.location.pathname + router.state.location.search).toBe('/conditions/c2?body=knee&side=right')

    await userEvent.click(screen.getByRole('button', { name: 'Körperfilter Knie · rechts entfernen' }))
    expect(await screen.findByText('Asthma (synthetisch)')).toBeInTheDocument()
    expect(screen.getByText('Ausgeheilt synthetisch')).toBeInTheDocument()
  })
})
