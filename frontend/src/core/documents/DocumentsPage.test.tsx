/** Documents list: facets/filters, family view, upload dialog (multipart fields), batch reprocess. Synthetic data. */
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { demoPerson, installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { fakeDocument } from './testData'

const T = { timeout: 10000 }

const otherPerson = { ...demoPerson, id: 'p2', displayName: 'Demo Mutter', slug: 'demo-mutter', color: 'person-4' }

function handlers(extra: Record<string, (call: FakeCall) => unknown> = {}) {
  return {
    'GET /api/v1/persons': () => ({ items: [demoPerson, otherPerson], total: 2 }),
    'GET /api/v1/documents': (call: FakeCall) => {
      const docs = [
        fakeDocument(),
        fakeDocument({ id: 'd2', title: 'Synthetischer Arztbrief', kind: 'letter', textSource: 'none', documentDate: '2025-06-02' }),
        fakeDocument({ id: 'd3', personId: 'p2', title: 'Brief der Mutter', kind: 'letter' }),
      ]
      const personId = call.query.get('person_id')
      let items = personId ? docs.filter((d) => d.personId === personId) : docs
      if (call.query.get('year')) items = items.filter((d) => String(d.documentDate).startsWith(call.query.get('year')!))
      if (call.query.get('kind')) items = items.filter((d) => d.kind === call.query.get('kind'))
      return { items, total: items.length }
    },
    'GET /api/v1/documents/facets': () => ({
      years: [
        { value: '2026', label: '2026', count: 1 },
        { value: '2025', label: '2025', count: 1 },
      ],
      kinds: [
        { value: 'lab_report', label: 'Laborbefund', count: 1 },
        { value: 'letter', label: 'Arztbrief', count: 1 },
      ],
      providers: [{ value: 'prov1', label: 'Praxis Beispiel', count: 1 }],
      total: 2,
    }),
    'GET /api/v1/providers': () => ({ items: [{ id: 'prov1', name: 'Praxis Beispiel', kind: 'praxis' }], total: 1 }),
    ...extra,
  }
}

describe('documents page', { timeout: 30000 }, () => {
  it('lists documents with thumbnails, filters by year and kind via the API', async () => {
    const api = installFakeApi(handlers())
    renderApp('/documents')
    expect(await screen.findByRole('heading', { level: 1, name: 'Dokumente' }, T)).toBeInTheDocument()
    expect(await screen.findByText('Synthetischer Laborbefund', {}, T)).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Arztbrief')).toBeInTheDocument()
    expect(document.querySelector('img[src="/api/v1/documents/d1/pages/1/thumb?width=96"]')).toBeTruthy()

    const year = await screen.findByRole('combobox', { name: 'Jahr' }, T)
    await waitFor(() => expect(within(year).getByRole('option', { name: '2025 (1)' })).toBeInTheDocument(), T)
    await userEvent.selectOptions(year, '2025')
    await waitFor(() => expect(screen.queryByText('Synthetischer Laborbefund')).not.toBeInTheDocument(), T)
    expect(api.calls.some((c) => c.path === '/api/v1/documents' && c.query.get('year') === '2025')).toBe(true)

    await userEvent.click(screen.getByRole('button', { name: /^Arztbrief/ }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/documents' && c.query.get('kind') === 'letter')).toBe(true), T)

    await userEvent.click(screen.getByRole('button', { name: 'Ohne Text' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/documents' && c.query.get('has_text') === 'false')).toBe(true), T)
  })

  it('shows all persons in the family view with a person column', async () => {
    const api = installFakeApi(handlers())
    renderApp('/documents')
    await screen.findByText('Synthetischer Laborbefund', {}, T)
    expect(screen.queryByText('Brief der Mutter')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Alle Personen' }))
    expect(await screen.findByText('Brief der Mutter', {}, T)).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Person' })).toBeInTheDocument()
    expect(screen.getAllByText('Demo Mutter').length).toBeGreaterThan(0)
    expect(api.calls.some((c) => c.path === '/api/v1/documents' && !c.query.has('person_id'))).toBe(true)
  })

  it('uploads with details: person, kind, date, provider and title go into the multipart form', async () => {
    let uploaded = ''
    installFakeApi(
      handlers({
        'POST /api/v1/documents': (call) => {
          uploaded = String(call.body)
          return { document: fakeDocument({ id: 'd9', status: 'pending', title: 'Neuer Befund' }), duplicate: false }
        },
      }),
    )
    renderApp('/documents')
    await screen.findByText('Synthetischer Laborbefund', {}, T)
    await userEvent.click(screen.getByRole('button', { name: 'Mit Angaben hochladen' }))
    const dialog = await screen.findByRole('dialog', {}, T)
    const file = new File(['%PDF-1.4 synthetic'], 'neuer-befund.pdf', { type: 'application/pdf' })
    fireEvent.change(within(dialog).getByTestId('doc-upload-input'), { target: { files: [file] } })
    expect(await within(dialog).findByText('neuer-befund.pdf')).toBeInTheDocument()
    await userEvent.selectOptions(within(dialog).getByLabelText('Art'), 'letter')
    fireEvent.change(within(dialog).getByLabelText('Datum'), { target: { value: '2026-02-01' } })
    await waitFor(() => expect(within(dialog).getByRole('option', { name: 'Praxis Beispiel' })).toBeInTheDocument(), T)
    await userEvent.selectOptions(within(dialog).getByLabelText('Einrichtung'), 'prov1')
    await userEvent.type(within(dialog).getByLabelText('Titel'), 'Neuer Befund')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Hochladen' }))
    await waitFor(() => expect(uploaded).toContain('%PDF-1.4 synthetic'), T)
    for (const [name, value] of [
      ['person_id', 'p1'],
      ['kind', 'letter'],
      ['document_date', '2026-02-01'],
      ['provider_id', 'prov1'],
      ['title', 'Neuer Befund'],
    ]) {
      expect(uploaded).toMatch(new RegExp(`name="${name}"\\r\\n\\r\\n${value}\\r\\n`))
    }
    expect(await screen.findByText(/neuer-befund.pdf hochgeladen/, {}, T)).toBeInTheDocument()
  })

  it('queues text recognition for documents without text', async () => {
    const api = installFakeApi(handlers({ 'POST /api/v1/documents/reprocess-batch': () => ({ queued: 1 }) }))
    renderApp('/documents')
    await screen.findByText('Synthetischer Laborbefund', {}, T)
    await userEvent.click(screen.getByRole('button', { name: 'Ohne Text neu erkennen' }))
    expect(await screen.findByText('1 Dokument wird neu erkannt.', {}, T)).toBeInTheDocument()
    const call = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/documents/reprocess-batch')
    expect(call?.query.get('person_id')).toBe('p1')
  })

  it('survives a backend without facets (smoke shape)', async () => {
    installFakeApi()
    renderApp('/documents')
    expect(await screen.findByRole('heading', { level: 1, name: 'Dokumente' }, T)).toBeInTheDocument()
    expect(await screen.findByText('Noch keine Dokumente', {}, T)).toBeInTheDocument()
  })
})
