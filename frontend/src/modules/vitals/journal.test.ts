import { describe, expect, it, vi } from 'vitest'
import { chartTheme } from '@/core/charts'
import { advanceDraft, chartPlainText, clipEventRange, draftRange, eventContainsAt, journalCreateUrl, journalInputIso, journalWindow, visibleJournalEvents, type JournalEvent } from './journal'
import { buildChartOption, handleVitalChartClick, type VitalsChartProps } from './VitalsChart'
import { fakeSeries } from './testFixtures'

const t = ((key: string) => key) as never
const syntheticEvent = (overrides: Partial<JournalEvent> = {}): JournalEvent => ({
  id: 'test-event', personId: 'p1', kind: 'sport', title: 'Synthetische Aktivität',
  startAt: '2026-11-30T06:00:00Z', endAt: '2026-11-30T07:00:00Z', source: 'manual', ...overrides,
})

describe('journal ranges on vitals', () => {
  it('uses overlap, an exclusive end and the selected person; clips intervals without inventing point durations', () => {
    const window = journalWindow('2026-11-30', '2026-11-30')
    const from = Date.parse(window.start!)
    const to = Date.parse(window.end!)
    const interval = syntheticEvent({ startAt: new Date(from - 60_000).toISOString(), endAt: new Date(from + 60_000).toISOString() })
    const point = syntheticEvent({ id: 'point', startAt: new Date(from).toISOString(), endAt: null })
    const foreign = syntheticEvent({ id: 'foreign', personId: 'p2' })
    const boundary = syntheticEvent({ id: 'boundary', startAt: new Date(to).toISOString(), endAt: null })
    const ended = syntheticEvent({ id: 'ended', startAt: new Date(from - 60_000).toISOString(), endAt: new Date(from).toISOString() })
    expect(visibleJournalEvents([boundary, interval, point, foreign, ended], 'p1', window).map((event) => event.id)).toEqual(['point', 'test-event'])
    expect(clipEventRange(interval, from, to - 1)).toEqual({ start: from, end: from + 60_000 })
    expect(clipEventRange(point, from, to - 1)).toEqual({ start: from, end: null })
    expect(eventContainsAt(interval, point.startAt)).toBe(true)
    expect(eventContainsAt(interval, interval.endAt!)).toBe(false)
    expect(eventContainsAt(point, point.startAt)).toBe(true)
  })

  it('keeps exact ordered UTC timestamps from two raw points and rejects invalid manual dates', () => {
    const earlier = '2026-11-30T06:30:01.123Z'
    const later = '2026-11-30T06:45:00.527Z'
    const draft = advanceDraft(advanceDraft({ start: '', end: '' }, later), earlier)
    const range = draftRange(draft)!
    expect(range).toEqual({ startAt: earlier, endAt: later })
    const query = new URL(journalCreateUrl(range), 'https://app.test').searchParams
    expect(query.get('start')).toBe(earlier)
    expect(query.get('end')).toBe(later)
    expect(draftRange({ start: '2026-11-30T07:00', end: '2026-11-30T06:00' })).toBeNull()
    expect(journalInputIso('2026-02-31T12:00')).toBeNull()
    expect(chartPlainText('{a|Text}')).not.toMatch(/[{}|]/)
  })

  it('draws interval and instant overlays on both BP panels without additional y-values', () => {
    const events = [syntheticEvent(), syntheticEvent({ id: 'point', startAt: '2026-11-30T07:30:00Z', endAt: null }), syntheticEvent({ id: 'foreign', personId: 'p2' })]
    const theme = { ...chartTheme(), series: ['c1', 'c2', 'c3'], event: 'event-color' }
    const result = buildChartOption({ type: 'bp', bucket: 'raw', main: { label: 'Demo', series: fakeSeries() }, journalEvents: events, rangeFrom: '2026-11-29', rangeTo: '2026-11-30' }, theme, t)
    const overlays = (result.series as Array<{ data: unknown[]; xAxisIndex: number; yAxisIndex: number; markArea?: { data: unknown[] }; markLine?: { data: unknown[] } }>).filter((series) => series.markArea)
    expect(overlays.map((s) => s.xAxisIndex)).toEqual([0, 1])
    for (const overlay of overlays) {
      expect(overlay.data).toEqual([])
      expect(overlay.markArea?.data).toEqual([[{ name: 'journal-event:test-event', xAxis: Date.parse(events[0].startAt) }, { xAxis: Date.parse(events[0].endAt!) }]])
      expect(overlay.markLine?.data).toEqual([{ name: 'journal-event:point', xAxis: Date.parse(events[1].startAt) }])
    }
  })

  it('renders the marker layer in ECharts, not only in the option object', async () => {
    const echarts = await import('echarts')
    const chart = echarts.init(null, undefined, { renderer: 'svg', ssr: true, width: 800, height: 420 })
    try {
      const eventColor = '#e69252'
      chart.setOption(buildChartOption({
        type: 'bp', bucket: 'raw', main: { label: 'Demo', series: fakeSeries() },
        journalEvents: [syntheticEvent(), syntheticEvent({ id: 'point', startAt: '2026-11-30T08:00:00Z', endAt: null })],
        rangeFrom: '2026-11-30', rangeTo: '2026-11-30',
      }, { ...chartTheme(), series: ['#1364aa', '#9988cc', '#149766'], event: eventColor }, t))
      const svg = chart.renderToSVGString()
      expect(svg).toContain(`fill="${eventColor}"`)
      expect(svg).toContain(`stroke="${eventColor}"`)
    } finally {
      chart.dispose()
    }
  })

  it('opens only own event markers and never selects grouped/compared data as an annotation point', () => {
    const onTimeSelect = vi.fn()
    const onSelect = vi.fn()
    const onEventOpen = vi.fn()
    const props: VitalsChartProps = { type: 'bp', bucket: 'raw', main: { label: 'Demo', series: fakeSeries() }, journalEvents: [syntheticEvent()], onTimeSelect, onSelect, onEventOpen }
    const at = '2026-11-30T06:30:01.123Z'
    const point = { own: true, id: 'g1', n: 1, value: [at, 128] }
    handleVitalChartClick(props, { componentType: 'series', data: point })
    handleVitalChartClick(props, { componentType: 'series', data: { ...point, own: false } })
    handleVitalChartClick({ ...props, bucket: 'week' }, { componentType: 'series', data: point })
    handleVitalChartClick(props, { componentType: 'markLine', name: 'journal-event:test-event' })
    handleVitalChartClick(props, { componentType: 'markLine', name: 'journal-event:foreign' })
    expect(onTimeSelect).toHaveBeenCalledExactlyOnceWith(at)
    expect(onSelect).not.toHaveBeenCalled()
    expect(onEventOpen).toHaveBeenCalledExactlyOnceWith('test-event')
    handleVitalChartClick({ ...props, onTimeSelect: undefined }, { componentType: 'series', data: point })
    expect(onSelect).toHaveBeenCalledExactlyOnceWith('g1')
  })
})
