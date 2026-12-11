import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { makeOverview } from '@/core/body/figure/overview.fixture'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { HearingReviewer } from './hearing/HearingReviewer'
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
  hearingAvailable: false,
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
    expect(proceduresModule.routes?.map((r) => r.path)).toEqual([
      'procedures', 'procedures/:procedureId', 'procedures/:procedureId/hearing',
    ])
    expect(proceduresModule.captureReviewers?.map((r) => r.kind)).toEqual(['procedures.befund', 'procedures.hearing'])
    expect(proceduresModule.captureReviewers?.[1].component).toBe(HearingReviewer)
  })

  it('offers "Hörmessungen" only on examinations with hearingAvailable', async () => {
    const tests = [
      { ...base, id: 'lung', kind: 'function_test', title: 'Lungenfunktion Synthetik', performedOn: '2026-02-01', hearingAvailable: false },
      { ...base, id: 'ears', kind: 'function_test', title: 'Tonaudiogramm Synthetik', performedOn: '2026-03-01', hearingAvailable: true },
    ]
    installFakeApi({ 'GET /api/v1/procedures': () => ({ items: tests, total: tests.length }) })
    const { router } = renderApp('/procedures/ears')
    expect(await screen.findByRole('link', { name: 'Hörmessungen' }, { timeout: 10000 })).toHaveAttribute('href', '/procedures/ears/hearing')
    await router.navigate('/procedures/lung')
    expect(await screen.findByRole('heading', { name: 'Lungenfunktion Synthetik' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Hörmessungen' })).not.toBeInTheDocument()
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

  it('narrows the list to a body part with the body filter', async () => {
    const api = installFakeApi({
      'GET /api/v1/procedures': () => ({ items: rows, total: rows.length }),
      'GET /api/v1/body/overview': () => makeOverview({ knee: [1, 0] }),
      'GET /api/v1/body/refs': () => ({ ids: ['r2'] }),
    })
    renderApp('/procedures?body=knee&side=left')
    expect(await screen.findByText('Röntgen Synthetik', {}, { timeout: 10000 })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('MRT Synthetik')).not.toBeInTheDocument())
    const asked = api.calls.find((c) => c.path === '/api/v1/body/refs')!.query
    expect(Object.fromEntries(asked)).toEqual({ person_id: 'p1', ref_type: 'procedure', body_area: 'knee', body_side: 'left' })

    fireEvent.click(screen.getByRole('button', { name: 'Körperfilter Knie · links entfernen' }))
    expect(await screen.findByText('MRT Synthetik')).toBeInTheDocument()
    expect(screen.getByText('Röntgen Synthetik')).toBeInTheDocument()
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

describe('HearingReviewer', () => {
  const payload = {
    performed_on: '2026-03-12',
    provider_name: 'HNO-Praxis Beispiel (fiktiv)',
    audiogram: [
      { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 15 },
      { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 20 },
      { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 200 },
    ],
    teoae: [],
    caloric: [{ ear: 'left', temperature_c: 30, glp_deg_per_second: 12 }],
  }

  it('shows the photo values in the grid as AI suggestion and edits the snake_case payload', () => {
    const onChange = vi.fn()
    const checks = [
      { item: '/audiogram/2/db_hl', rule: 'plausible', status: 'fail' as const, message: 'Wert außerhalb von −30 bis 150 dB' },
      { item: '/audiogram/1', rule: 'unique', status: 'fail' as const, message: 'Doppelt' },
    ]
    const { container } = render(<HearingReviewer captureId="c1" kind="procedures.hearing" payload={payload} checks={checks} onChange={onChange} />)
    // Two different values for one key: the first is shown and the cell says so; out-of-range values are marked.
    const doubled = screen.getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz')
    expect(doubled).toHaveValue('15')
    expect(doubled.closest('.field')).toHaveAttribute('data-conflict', 'true')
    expect(screen.getByLabelText('Linkes Ohr, Knochenleitung, 2000 Hz')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Linkes Ohr, Knochenleitung, 2000 Hz: Wert außerhalb von −30 bis 150 dB')).toBeInTheDocument()
    expect(screen.queryByText(/Doppelt/)).not.toBeInTheDocument()
    expect(container.querySelectorAll('.proc-hearing-cell.is-ki')).toHaveLength(3)
    expect(screen.getByLabelText(/Datum laut Ausdruck/).closest('.field')).toHaveClass('is-ki')

    fireEvent.change(screen.getByLabelText('Linkes Ohr, Knochenleitung, 2000 Hz'), { target: { value: '20,5' } })
    expect(screen.getByLabelText('Linkes Ohr, Knochenleitung, 2000 Hz').closest('.field')).not.toHaveClass('is-ki')
    expect(container.querySelectorAll('.proc-hearing-cell.is-ki')).toHaveLength(2)
    expect(onChange).toHaveBeenLastCalledWith({
      performed_on: '2026-03-12',
      provider_name: 'HNO-Praxis Beispiel (fiktiv)',
      audiogram: [
        { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 15 },
        { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 20.5 },
      ],
      teoae: [],
      caloric: [{ ear: 'left', temperature_c: 30, glp_deg_per_second: 12 }],
    })

    // Text that is not a number stays text, so saving fails visibly instead of dropping the value.
    fireEvent.change(screen.getByLabelText('Linkes Ohr, 30 °C, GLP (°/s)'), { target: { value: '12a' } })
    expect(screen.getByLabelText('Linkes Ohr, 30 °C, GLP (°/s)')).toHaveAttribute('aria-invalid', 'true')
    expect(onChange.mock.lastCall?.[0].caloric).toEqual([{ ear: 'left', temperature_c: 30, glp_deg_per_second: '12a' }])
  })

  it('reviews the caloric columns, the summary rows and the printed words in the same grid', () => {
    const onChange = vi.fn()
    const caloric = {
      performed_on: null,
      provider_name: null,
      audiogram: [],
      teoae: [{ ear: 'right', reproducibility_pct: null, snr_db: null, stability_pct: 93, peak_db: 81.5 }],
      caloric: [
        { ear: 'right', temperature_c: 44, medium: 'air', direction: 'right', beats: 41, glp_deg_per_second: 16.5, time_s: -2 },
        { ear: 'left', temperature_c: 44, medium: 'water', direction: 'left', beats: -37, glp_deg_per_second: null },
      ],
      caloric_summary: { spontaneous: { direction: 'left', time_s: -1, considered: true }, side_difference: { glp: 11.2 } },
    }
    const checks = [
      { item: '/caloric/0/time_s', rule: 'plausible', status: 'fail' as const, message: 'Zeit kleiner als 0 s' },
      { item: '/caloric_summary/spontaneous/time_s', rule: 'plausible', status: 'fail' as const, message: 'Zeit kleiner als 0 s' },
    ]
    const { container } = render(<HearingReviewer captureId="c3" kind="procedures.hearing" payload={caloric} checks={checks} onChange={onChange} />)
    expect(screen.getByText('Rechtes Ohr, 44 °C, t (s): Zeit kleiner als 0 s')).toBeInTheDocument()
    expect(screen.getByText('Spontannystagmus, t (s): Zeit kleiner als 0 s')).toBeInTheDocument()
    expect(screen.getByLabelText('Rechtes Ohr, 44 °C, t (s)')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Rechtes Ohr, Stabilität (%)')).toHaveValue('93')
    expect(screen.getByLabelText('Linkes Ohr, 44 °C, Schlagzahl')).toHaveValue('-37')
    expect(screen.getByLabelText('Spontannystagmus')).toHaveValue('yes')
    // Two media on one printout: the first is shown and the field says so.
    const medium = screen.getByLabelText('Reizmedium')
    expect(medium).toHaveValue('air')
    expect(medium.closest('.field')).toHaveAttribute('data-conflict', 'true')
    expect(within(medium.closest('.field') as HTMLElement).getByText(/verschiedene Werte \(Luft \/ Wasser\)/)).toBeInTheDocument()
    expect(container.querySelectorAll('.field.is-ki')).toHaveLength(13)

    // A direction that is not R/L stays text so saving fails visibly; the summary keeps its snake_case shape.
    fireEvent.change(screen.getByLabelText('Linkes Ohr, 44 °C, Richtung (R/L)'), { target: { value: 'x' } })
    expect(screen.getByLabelText('Linkes Ohr, 44 °C, Richtung (R/L)')).toHaveAttribute('aria-invalid', 'true')
    fireEvent.change(screen.getByLabelText('Richtungsüberwiegen (%), Schlagzahl'), { target: { value: '4' } })
    expect(onChange.mock.lastCall?.[0].caloric).toEqual([
      { ear: 'right', temperature_c: 44, medium: 'air', direction: 'right', beats: 41, glp_deg_per_second: 16.5, time_s: -2 },
      { ear: 'left', temperature_c: 44, medium: 'air', direction: 'x', beats: -37, glp_deg_per_second: null },
    ])
    expect(onChange.mock.lastCall?.[0].caloric_summary).toEqual({
      spontaneous: { direction: 'left', time_s: -1, considered: true },
      side_difference: { glp: 11.2 },
      directional_preponderance: { beats: 4 },
    })
    expect(onChange.mock.lastCall?.[0].teoae).toEqual([{ ear: 'right', reproducibility_pct: null, snr_db: null, stability_pct: 93, peak_db: 81.5 }])
  })

  const chartPayload = {
    performed_on: '2026-03-12',
    provider_name: null,
    audiogram: [
      { ear: 'right', conduction: 'air', frequency_hz: 500, db_hl: 20, from_chart: true },
      { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 25, from_chart: true },
      { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 10 },
    ],
    teoae: [],
    caloric: [],
  }

  it('marks values read off the chart and keeps the mark in the payload until the value is changed', () => {
    const onChange = vi.fn()
    const { container, rerender } = render(<HearingReviewer captureId="c4" kind="procedures.hearing" payload={chartPayload} checks={[]} onChange={onChange} />)
    expect(screen.getByText('2 Werte sind nicht als Zahl gedruckt, sondern aus der Kurve abgelesen – bitte jeden mit dem Foto vergleichen.')).toBeInTheDocument()
    const fromChart = screen.getByLabelText('Rechtes Ohr, Luftleitung, 500 Hz')
    expect(fromChart.closest('.field')).toHaveAttribute('data-chart', 'true')
    expect(fromChart).toHaveAccessibleDescription('KI-Vorschlag aus dem Foto Aus der Kurve abgelesen – bitte mit dem Foto vergleichen')
    const printed = screen.getByLabelText('Linkes Ohr, Knochenleitung, 2000 Hz')
    expect(printed.closest('.field')).toHaveClass('is-ki')
    expect(printed.closest('.field')).not.toHaveAttribute('data-chart')
    expect(container.querySelectorAll('.proc-hearing-chart-mark')).toHaveLength(2)

    // A changed value is the person's own: no mark, no from_chart; the other value read off the chart keeps it.
    fireEvent.change(screen.getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz'), { target: { value: '30' } })
    expect(screen.getByLabelText('Rechtes Ohr, Luftleitung, 1000 Hz').closest('.field')).not.toHaveAttribute('data-chart')
    expect(screen.getByText('1 Wert ist nicht als Zahl gedruckt, sondern aus der Kurve abgelesen – bitte mit dem Foto vergleichen.')).toBeInTheDocument()
    expect(onChange.mock.lastCall?.[0].audiogram).toEqual([
      { ear: 'right', conduction: 'air', frequency_hz: 500, db_hl: 20, from_chart: true },
      { ear: 'right', conduction: 'air', frequency_hz: 1000, db_hl: 30 },
      { ear: 'left', conduction: 'bone', frequency_hz: 2000, db_hl: 10 },
    ])

    // Applied (read-only): nothing left to compare, so no mark and no note.
    rerender(<HearingReviewer captureId="c4" kind="procedures.hearing" payload={chartPayload} checks={[]} onChange={onChange} readOnly />)
    expect(container.querySelectorAll('[data-chart]')).toHaveLength(0)
    expect(screen.queryByText(/aus der Kurve abgelesen/)).not.toBeInTheDocument()
  })

  it('is read-only without AI style once the capture is applied', () => {
    const { container } = render(
      <HearingReviewer captureId="c2" kind="procedures.hearing" payload={payload} checks={[]} onChange={vi.fn()} readOnly />,
    )
    expect(container.querySelectorAll('.is-ki')).toHaveLength(0)
    expect(screen.getByLabelText('Linkes Ohr, 30 °C, GLP (°/s)')).toHaveAttribute('readonly')
  })
})
