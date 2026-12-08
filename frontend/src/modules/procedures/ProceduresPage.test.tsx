import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import proceduresModule from './index'
import { ProcedureReviewer } from './ProcedureReviewer'

const base = {
  personId: 'p1',
  bodyRegion: null,
  providerId: null,
  providerName: null,
  providerText: null,
  indication: null,
  findingsSummary: null,
  note: null,
  origin: 'manual',
  reports: [],
  imagingStudies: [],
  createdAt: '2026-03-12T10:00:00Z',
  updatedAt: '2026-03-12T10:00:00Z',
}

const rows = [
  {
    ...base,
    id: 'r1',
    kind: 'mri',
    title: 'MRT Synthetik',
    bodyRegion: 'Kopf',
    performedOn: '2026-03-12',
    findingsSummary: 'Erste synthetische Zeile.\nZweite synthetische Zeile.',
    reports: [{ type: 'document', id: 'd1', label: 'Synthetischer Befundbrief' }],
    imagingStudies: [{ id: 's1', label: 'Synthetische Studie', url: '/imaging/studies/s1', available: true }],
  },
  { ...base, id: 'r2', kind: 'xray', title: 'Röntgen Synthetik', performedOn: '2025-01-05' },
]

describe('procedures module', () => {
  it('declares nav, routes and reviewer', () => {
    expect(proceduresModule.id).toBe('procedures')
    expect(proceduresModule.nav?.[0]).toMatchObject({ group: 'record', order: 30, icon: 'scan' })
    expect(proceduresModule.routes?.map((r) => r.path)).toEqual(['procedures', 'procedures/:procedureId'])
    expect(proceduresModule.captureReviewers?.[0].kind).toBe('procedures.befund')
  })

  it('lists, filters by kind, deep-links a row and shows the verbatim assessment and links', async () => {
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: rows, total: rows.length }),
      'GET /api/v1/procedures/imaging-studies': () => ({
        available: true,
        items: [{ id: 's1', label: 'Synthetische Studie', url: '/imaging/studies/s1', available: true }],
      }),
    })
    renderApp('/procedures/r1')
    expect(await screen.findByText('Röntgen Synthetik', {}, { timeout: 10000 })).toBeInTheDocument()
    const quote = await screen.findByText(/Erste synthetische Zeile\./)
    expect(quote.tagName).toBe('BLOCKQUOTE')
    expect(quote.textContent).toContain('\nZweite synthetische Zeile.')
    expect(screen.getAllByText('12.03.2026').length).toBeGreaterThan(0)
    await waitFor(
      () => {
        const call = [...api.calls]
          .reverse()
          .find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'procedures')
        expect((call?.body as { selection?: { id: string } } | undefined)?.selection?.id).toBe('r1')
      },
      { timeout: 10000 },
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByRole('link', { name: 'Synthetischer Befundbrief' })).toHaveAttribute('href', '/documents/d1')
    expect(await screen.findByRole('link', { name: 'Synthetische Studie' })).toHaveAttribute('href', '/imaging/studies/s1')

    fireEvent.click(screen.getByRole('button', { name: /^Röntgen/ }))
    expect(screen.queryByText('MRT Synthetik', { selector: 'strong' })).not.toBeInTheDocument()
  })

  it('hides the imaging section when no imaging module is installed', async () => {
    installFakeApi({
      'GET /api/v1/procedures': () => ({ items: [rows[1]], total: 1 }),
      'GET /api/v1/procedures/imaging-studies': () => ({ available: false, items: [] }),
    })
    renderApp('/procedures/r2')
    expect(await screen.findAllByText('Röntgen Synthetik', {}, { timeout: 10000 })).not.toHaveLength(0)
    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByText('Kein Befundbericht verknüpft.')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Bildgebung' })).not.toBeInTheDocument())
  })

  it('creates an examination with a camelCase body', async () => {
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: [], total: 0 }),
      'POST /api/v1/procedures': (call) => ({ ...base, id: 'r9', ...(call.body as object) }),
    })
    renderApp('/procedures')
    fireEvent.click((await screen.findAllByRole('button', { name: /Erste Untersuchung erfassen/ }, { timeout: 10000 }))[0])
    const form = await screen.findByRole('form', { name: 'Untersuchung erfassen' })
    fireEvent.change(within(form).getByLabelText('Art', { exact: false }), { target: { value: 'ultrasound' } })
    fireEvent.change(within(form).getByLabelText('Untersuchung'), { target: { value: 'Ultraschall Synthetik' } })
    fireEvent.change(within(form).getByLabelText('Datum'), { target: { value: '2026-02-01' } })
    fireEvent.change(within(form).getByLabelText(/^Beurteilung/), { target: { value: '  Zeile A.\nZeile B.  ' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/procedures')).toBeTruthy())
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/procedures')!.body
    expect(body).toMatchObject({
      personId: 'p1',
      kind: 'ultrasound',
      title: 'Ultraschall Synthetik',
      performedOn: '2026-02-01',
      findingsSummary: 'Zeile A.\nZeile B.',
      bodyRegion: null,
    })
  })
})

describe('ProcedureReviewer', () => {
  it('marks AI fields, shows failing checks and edits the payload', () => {
    const onChange = vi.fn()
    const payload = { kind: null, title: 'MRT Synthetik', performed_on: null, findings_summary: 'Synthetischer Text.' }
    const checks = [
      { item: '/performed_on', rule: 'date_present', status: 'fail' as const, message: 'Untersuchungsdatum fehlt' },
      { item: '/kind', rule: 'kind_present', status: 'warn' as const, message: 'Art fehlt' },
      { item: '/title', rule: 'verbatim', status: 'ok' as const, message: 'steht im Text' },
    ]
    const { container } = render(<ProcedureReviewer captureId="c1" kind="procedures.befund" payload={payload} checks={checks} onChange={onChange} />)
    expect(screen.getByText('Untersuchungsdatum fehlt')).toBeInTheDocument()
    expect(screen.getByText('Art fehlt')).toBeInTheDocument()
    expect(screen.queryByText('steht im Text')).not.toBeInTheDocument()
    expect(container.querySelectorAll('.field.is-ki').length).toBeGreaterThan(4)
    fireEvent.change(screen.getByDisplayValue('MRT Synthetik'), { target: { value: 'MRT Synthetik neu' } })
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ title: 'MRT Synthetik neu' }))
  })
})
