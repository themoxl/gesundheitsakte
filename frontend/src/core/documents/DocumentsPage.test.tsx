/** Documents list: facets/filters, family view, upload dialog (multipart fields), batch reprocess. Synthetic data. */
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { makeOverview } from '@/core/body/figure/overview.fixture'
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
          return {
            document: fakeDocument({ id: 'd9', kind: 'examination_report', status: 'pending', title: 'Neuer Befund' }),
            duplicate: false,
          }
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
    const kind = within(dialog).getByLabelText('Art')
    expect(kind).toHaveValue('auto')
    await userEvent.selectOptions(kind, within(kind).getByRole('option', { name: 'Untersuchungsbefund' }))
    fireEvent.change(within(dialog).getByLabelText('Datum'), { target: { value: '2026-02-01' } })
    await waitFor(() => expect(within(dialog).getByRole('option', { name: 'Praxis Beispiel' })).toBeInTheDocument(), T)
    await userEvent.selectOptions(within(dialog).getByLabelText('Einrichtung'), 'prov1')
    await userEvent.type(within(dialog).getByLabelText('Titel'), 'Neuer Befund')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Hochladen' }))
    await waitFor(() => expect(uploaded).toContain('%PDF-1.4 synthetic'), T)
    for (const [name, value] of [
      ['person_id', 'p1'],
      ['kind', 'examination_report'],
      ['document_date', '2026-02-01'],
      ['provider_id', 'prov1'],
      ['title', 'Neuer Befund'],
    ]) {
      expect(uploaded).toMatch(new RegExp(`name="${name}"\\r\\n\\r\\n${value}\\r\\n`))
    }
    expect(await screen.findByText(/neuer-befund.pdf hochgeladen/, {}, T)).toBeInTheDocument()
  })

  it('uploads with "detect automatically" as the default kind', async () => {
    let uploaded = ''
    installFakeApi(
      handlers({
        'POST /api/v1/documents': (call) => {
          uploaded = String(call.body)
          return { document: fakeDocument({ id: 'd9', kind: 'other', status: 'pending' }), duplicate: false }
        },
      }),
    )
    renderApp('/documents')
    await screen.findByText('Synthetischer Laborbefund', {}, T)
    expect(screen.getByLabelText('Art neuer Dokumente')).toHaveValue('auto')
    await userEvent.click(screen.getByRole('button', { name: 'Mit Angaben hochladen' }))
    const dialog = await screen.findByRole('dialog', {}, T)
    expect(within(dialog).getByLabelText('Art')).toHaveValue('auto')
    expect(within(dialog).getByText(/aus Text, Titel und Dateiname bestimmt/)).toBeInTheDocument()
    expect(within(dialog).getByRole('option', { name: 'Untersuchungsbefund' })).toBeInTheDocument()
    fireEvent.change(within(dialog).getByTestId('doc-upload-input'), {
      target: { files: [new File(['synthetic'], 'hoertest.jpg', { type: 'image/jpeg' })] },
    })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Hochladen' }))
    await waitFor(() => expect(uploaded).toMatch(/name="kind"\r\n\r\nauto\r\n/), T)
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

  it('narrows the documents to a body part with the body filter, for one person only', async () => {
    const api = installFakeApi(
      handlers({
        'GET /api/v1/body/overview': () => makeOverview({ knee: [0, 1] }),
        'GET /api/v1/body/refs': () => ({ ids: ['d2'] }),
      }),
    )
    renderApp('/documents?body=knee&side=right')
    expect(await screen.findByText('Synthetischer Arztbrief', {}, T)).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Synthetischer Laborbefund')).not.toBeInTheDocument())
    const asked = api.calls.find((c) => c.path === '/api/v1/body/refs')!.query
    expect(Object.fromEntries(asked)).toEqual({ person_id: 'p1', ref_type: 'document', body_area: 'knee', body_side: 'right' })

    // The view of all persons lists everything: the filter belongs to one person.
    fireEvent.click(screen.getByRole('button', { name: 'Alle Personen' }))
    expect(await screen.findByText('Brief der Mutter', {}, T)).toBeInTheDocument()
    expect(screen.getByText('Synthetischer Laborbefund')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Körper' })).not.toBeInTheDocument()
  })
})
