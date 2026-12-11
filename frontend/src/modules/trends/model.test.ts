import type { LineSeriesOption, ScatterSeriesOption } from 'echarts'
import type { TFunction } from 'i18next'
import { describe, expect, it } from 'vitest'
import type { ChartTheme } from '@/core/charts'
import { buildTrendChart } from './TrendChart'
import { collectDaily, daysIn, dayTime, shiftDay, stats, type EcgTrend, type VitalSeries } from './model'
import { eventsInPeriod, groupJournalDays, journalCreateLink, journalPeriodBounds, journalRangeBands, journalSpan, orderedDays, type JournalEvent } from './journal'

const period = { from: '2025-03-29', to: '2025-03-31' }
const timestamp = (day: string) => new Date(`${day}T00:00:00`).toISOString()
const pulse: VitalSeries = { personId: 'p1', type: 'pulse', unit: '/min', bucket: 'day', truncated: false, components: [{ key: 'value', code: 'heart_rate', points: [
  { t: timestamp('2025-03-29'), v: 60, min: 55, max: 65, n: 2, id: null },
  { t: timestamp('2025-03-31'), v: 90, min: 90, max: 90, n: 1, id: null },
] }] }
const exam: EcgTrend = { id: 'e1', personId: 'p1', title: 'Synthetic ECG', performedOn: '2025-03-30', kind: 'resting', heartRateBpm: 75, qtcMs: null, qtcMethod: null }
const theme: ChartTheme = { axis: '#222', grid: '#333', series: ['#aaa', '#bbb', '#ccc', '#ddd', '#eee', '#fff'], band: '', bandLine: '', out: '', event: '#f80', zoneWarn: '', zoneDanger: '', tooltipBg: '#111', tooltipFg: '#fff', font: 'sans-serif' }
const t = ((key: string) => key) as TFunction
const journalEvent = (overrides: Partial<JournalEvent> = {}): JournalEvent => ({ id: 'j1', personId: 'p1', title: 'Synthetisches Journal-Ereignis', kind: 'sport', startAt: new Date('2025-03-29T22:00:00').toISOString(), endAt: new Date('2025-03-31T00:00:00').toISOString(), description: null, tags: [], source: 'manual', sourceRef: null, details: null, documents: [], createdAt: timestamp('2025-03-29'), updatedAt: timestamp('2025-03-29'), ...overrides })

describe('shared trend data', () => {
  it('uses the real dates and weighted recorded values, not the average of daily averages', () => {
    const daily = collectDaily({ pulse }, period)
    expect(daily.pulse.map((point) => point.day)).toEqual(['2025-03-29', '2025-03-31'])
    expect(stats(daily.pulse)).toEqual({ mean: 70, low: 55, high: 90, count: 3, days: 2 })
    expect(daysIn(period)).toEqual(['2025-03-29', '2025-03-30', '2025-03-31'])
    expect(shiftDay('2025-03-31', 1)).toBe('2025-04-01')
    expect(stats(daily.temperature)).toBeNull()
  })

  it('keeps missing days as gaps and draws ECG values as separate points', () => {
    const daily = collectDaily({ pulse }, period)
    const option = buildTrendChart(daily, [exam], period, exam.performedOn, theme, t)
    const series = option.series as (LineSeriesOption | ScatterSeriesOption)[]
    const curve = series.find((item) => item.name === 'metrics.pulse') as LineSeriesOption
    expect(curve.connectNulls).toBe(false)
    expect(curve.data?.[1]).toMatchObject({ day: exam.performedOn, value: [dayTime(exam.performedOn), null] })
    expect(series.find((item) => item.name === 'metrics.ecgHeartRate')).toMatchObject({ type: 'scatter', data: [{ day: exam.performedOn, value: [dayTime(exam.performedOn), 75], reported: true }] })
    expect(series.find((item) => item.name === 'panels.ecg')).toMatchObject({ type: 'scatter', data: [{ ecgCount: 1 }] })
    expect(option.grid).toHaveLength(2) // no empty BP/temperature tracks
  })

  it('includes body and respiration measurements in the shared timeline without mixing units', () => {
    const asSeries = (type: string, value: number, code: string): VitalSeries => ({ ...pulse, type, components: [{ key: 'value', code, points: [{ t: timestamp('2025-03-29'), v: value, min: value, max: value, n: 1, id: null }] }] })
    const daily = collectDaily({ weight: asSeries('weight', 70, 'body_weight'), spo2: asSeries('spo2', 98, 'oxygen_saturation') }, period)
    expect(daily.weight[0].mean).toBe(70)
    expect(daily.spo2[0].mean).toBe(98)
    const option = buildTrendChart(daily, [], period, period.from, theme, t)
    expect(option.grid).toHaveLength(2)
    expect((option.series as LineSeriesOption[]).map((series) => series.name)).toEqual(['metrics.spo2', 'metrics.weight'])
  })

  it('classifies overlapping journal intervals by local days, excludes an end at midnight, and guards the active person', () => {
    const interval = journalEvent()
    const point = journalEvent({ id: 'j2', startAt: new Date('2025-03-30T14:00:00').toISOString(), endAt: null, kind: 'coffee' })
    const foreign = journalEvent({ id: 'j3', personId: 'p2' })
    const invalid = journalEvent({ id: 'j4', startAt: 'invalid' })
    expect(journalSpan(interval)).toEqual({ from: '2025-03-29', to: '2025-03-30', interval: true })
    expect(journalSpan(point)).toEqual({ from: '2025-03-30', to: '2025-03-30', interval: false })
    const events = eventsInPeriod([interval, point, foreign, invalid], 'p1', period)
    expect(events).toHaveLength(2)
    const grouped = groupJournalDays(events, period)
    expect(grouped.get('2025-03-30')?.map((event) => event.id)).toEqual(['j1', 'j2'])
    expect(grouped.has('2025-03-31')).toBe(false)
    expect(journalRangeBands(events, period)).toEqual([{ from: '2025-03-29', to: '2025-03-30' }])
  })

  it('draws a distinct journal lane and whole-day intervals with no fabricated clock times', () => {
    const daily = collectDaily({ pulse }, period)
    const point = journalEvent({ id: 'j2', startAt: new Date('2025-03-31T07:30:00').toISOString(), endAt: null })
    const option = buildTrendChart(daily, [exam], period, exam.performedOn, theme, t, undefined, { events: [journalEvent(), point], range: { from: '2025-03-29', to: '2025-03-31' } })
    const series = option.series as (LineSeriesOption | ScatterSeriesOption)[]
    const journal = series.find((item) => item.name === 'panels.journal') as ScatterSeriesOption
    expect(journal.type).toBe('scatter')
    expect(journal.symbol).toBe('circle')
    expect(journal.data).toMatchObject([
      { day: '2025-03-29', value: [dayTime('2025-03-29'), 1], journalCount: 1 },
      { day: '2025-03-30', value: [dayTime('2025-03-30'), 1], journalCount: 1 },
      { day: '2025-03-31', value: [dayTime('2025-03-31'), 1], journalCount: 1 },
    ])
    expect(journal.markArea?.data?.[0]).toMatchObject([{ xAxis: Date.parse('2025-03-29T00:00:00Z') }, { xAxis: Date.parse('2025-03-31T00:00:00Z') }])
    expect(option.grid).toHaveLength(3)
    expect(series.find((item) => item.name === 'metrics.pulse')?.markArea?.data).toHaveLength(1)
  })

  it('prefills a whole-day inclusive selection with local midnight boundaries even across DST', () => {
    const dates = orderedDays('2025-03-31', '2025-03-29')
    const bounds = journalPeriodBounds(dates)
    expect(bounds.start).toBe(timestamp('2025-03-29'))
    expect(bounds.end).toBe(timestamp('2025-04-01'))
    const params = new URL(journalCreateLink(dates), 'https://example.test').searchParams
    expect(params.get('new')).toBe('1')
    expect(params.get('start')).toBe(bounds.start)
    expect(params.get('end')).toBe(bounds.end)
  })
})
