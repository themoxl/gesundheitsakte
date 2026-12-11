import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { EcgTrend, VitalSeries } from './model'
import type { JournalEvent } from './journal'

const day = '2025-01-15'
const ecg: EcgTrend = { id: 'e1', personId: 'p1', title: 'Demo EKG', performedOn: day, kind: 'resting', heartRateBpm: 75, qtcMs: 412, qtcMethod: 'Demo' }

describe('health trends page', () => {
  it('opens the day of an ECG, shows same-day measurements and changes the period', async () => {
    const fake = installFakeApi({
      'GET /api/v1/ecg/trends': () => ({ items: [ecg], total: 1 }),
      'GET /api/v1/vitals/series': (call) => {
        const type = call.query.get('type') ?? 'pulse'
        const result: VitalSeries = { personId: 'p1', bucket: 'day', unit: '/min', type, truncated: false, components: type === 'pulse' ? [{ key: 'value', code: 'heart_rate', points: [
          { t: new Date('2025-01-10T00:00:00').toISOString(), v: 65, min: 65, max: 65, n: 1, id: null },
          { t: new Date(`${day}T00:00:00`).toISOString(), v: 70, min: 65, max: 75, n: 2, id: null },
          { t: new Date('2025-01-20T00:00:00').toISOString(), v: 80, min: 80, max: 80, n: 1, id: null },
        ] }] : [] }
        return result
      },
    })
    localStorage.setItem('gesundheitsakte.thea.v1', JSON.stringify({ open: true }))
    renderApp(`/trends?date=${day}`)
    expect(await screen.findByRole('heading', { name: 'Gesundheitsverläufe' }, { timeout: 10000 })).toBeInTheDocument()
    const selected = await screen.findByRole('table', { name: /Vitalwerte an diesem Tag/ }, { timeout: 10000 })
    expect(within(selected).getByText('70,0 /min')).toBeInTheDocument()
    const window = screen.getByRole('table', { name: 'Vitalwerte rund um das EKG' })
    expect(within(window).getByText('Ø 65,0 /min')).toBeInTheDocument()
    expect(within(window).getByText('Ø 80,0 /min')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /Demo EKG/ })[0]).toHaveAttribute('href', '/ecg/e1')
    expect(within(selected).getByRole('link', { name: 'Puls' })).toHaveAttribute('href', `/vitals/pulse?date=${day}&range=7`)
    expect(fake.calls.some((call) => call.path === '/api/v1/ecg/trends' && call.query.get('person_id') === 'p1')).toBe(true)
    expect(fake.calls.filter((call) => call.path === '/api/v1/vitals/series').map((call) => call.query.get('type'))).toEqual(expect.arrayContaining(['spo2', 'respiratory_rate', 'weight', 'height', 'bmi']))
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() => expect(fake.calls.some((call) => call.path === '/api/v1/notes' && call.query.get('target_type') === 'ecg_exam' && call.query.get('target_id') === 'e1')).toBe(true))
    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(within(screen.getByRole('tabpanel')).getByRole('link', { name: 'Demo EKG' })).toHaveAttribute('href', '/ecg/e1')
    await waitFor(() => expect(fake.calls.some((call) => call.path === '/api/v1/thea/statements' && (call.body as { module?: string })?.module === 'trends')).toBe(true), { timeout: 10000 })
    fireEvent.click(screen.getByRole('button', { name: '90 Tage' }))
    await waitFor(() => expect(fake.calls.some((call) => call.path === '/api/v1/ecg/trends' && call.query.get('date_from') === '2024-11-01')).toBe(true))
    await waitFor(() => expect(fake.calls.some((call) => call.path === '/api/v1/thea/statements' && (call.body as { range?: { from?: string } })?.range?.from === '2024-11-01')).toBe(true), { timeout: 10000 })
  })

  it('shows journal-only periods, source links, and allows a day or editable inclusive range to be marked', async () => {
    const startAt = new Date(`${day}T08:30:00`).toISOString()
    const event: JournalEvent = { id: 'j1', personId: 'p1', kind: 'sport', title: 'Demo Aktivität', startAt, endAt: null, description: 'Synthetische Notiz', tags: ['demo'], source: 'manual', sourceRef: null, details: null, documents: [], createdAt: startAt, updatedAt: startAt }
    const fake = installFakeApi({
      'GET /api/v1/ecg/trends': () => ({ items: [], total: 0 }),
      'GET /api/v1/vitals/series': () => ({ components: [], personId: 'p1', bucket: 'day', type: 'pulse', unit: '/min', truncated: false }),
      'GET /api/v1/journal/events': () => ({ items: [event, { ...event, id: 'j2', personId: 'p2', title: 'Andere Person' }], total: 2 }),
    })
    renderApp(`/trends?date=${day}`)
    const link = await screen.findByRole('link', { name: /Demo Aktivität/ }, { timeout: 10000 })
    expect(link).toHaveAttribute('href', '/journal?event=j1')
    expect(within(link).getByText('Synthetische Notiz')).toBeInTheDocument()
    expect(screen.queryByText('Andere Person')).not.toBeInTheDocument()
    const fetch = fake.calls.find((call) => call.path === '/api/v1/journal/events')
    expect(fetch?.query.get('person_id')).toBe('p1')
    expect(fetch?.query.get('start')).toBe(new Date('2024-12-31T00:00:00').toISOString())
    expect(fetch?.query.get('end')).toBe(new Date('2025-01-30T00:00:00').toISOString())
    const dayLink = new URL(screen.getByRole('link', { name: 'Tag im Journal markieren' }).getAttribute('href')!, 'https://example.test')
    expect(dayLink.searchParams.get('start')).toBe(new Date(`${day}T00:00:00`).toISOString())
    expect(dayLink.searchParams.get('end')).toBe(new Date('2025-01-16T00:00:00').toISOString())
    fireEvent.click(screen.getByRole('button', { name: 'Zeitraum markieren' }))
    fireEvent.change(screen.getByLabelText('Erster Tag'), { target: { value: '2025-01-12' } })
    fireEvent.change(screen.getByLabelText('Letzter Tag'), { target: { value: '2025-01-17' } })
    const rangeLink = new URL(screen.getByRole('link', { name: 'Zeitraum im Journal erfassen' }).getAttribute('href')!, 'https://example.test')
    expect(rangeLink.searchParams.get('start')).toBe(new Date('2025-01-12T00:00:00').toISOString())
    expect(rangeLink.searchParams.get('end')).toBe(new Date('2025-01-18T00:00:00').toISOString())
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() => expect(fake.calls.some((call) => call.path === '/api/v1/notes' && call.query.get('target_type') === 'journal_event' && call.query.get('target_id') === 'j1')).toBe(true))
    expect(screen.getByRole('link', { name: 'Tagesnotiz im Journal erfassen' })).toHaveAttribute('href', expect.stringContaining('/journal?new=1'))
  })

  it('does not attach notes to a fabricated day entity when only aggregated measurements exist', async () => {
    const fake = installFakeApi({
      'GET /api/v1/ecg/trends': () => ({ items: [], total: 0 }),
      'GET /api/v1/vitals/series': (call) => ({ components: call.query.get('type') === 'weight' ? [{ key: 'value', code: 'body_weight', points: [{ t: new Date(`${day}T00:00:00`).toISOString(), v: 70, min: 70, max: 70, n: 1, id: null }] }] : [], personId: 'p1', bucket: 'day', type: call.query.get('type'), unit: 'kg', truncated: false }),
    })
    renderApp(`/trends?date=${day}`)
    await screen.findByRole('table', { name: /Vitalwerte an diesem Tag/ }, { timeout: 10000 })
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    const panel = screen.getByRole('tabpanel')
    expect(within(panel).getByRole('link', { name: 'Gewicht' })).toHaveAttribute('href', `/vitals/weight?date=${day}&range=7`)
    expect(within(panel).getByRole('link', { name: 'Tagesnotiz im Journal erfassen' })).toHaveAttribute('href', expect.stringContaining('/journal?new=1'))
    expect(fake.calls.filter((call) => call.path === '/api/v1/notes' && call.query.has('target_id'))).toHaveLength(0)
  })
})
