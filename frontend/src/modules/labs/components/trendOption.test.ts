import { describe, expect, it } from 'vitest'
import type { ChartTheme } from '@/core/charts'
import type { ReferenceStatus } from '../units'
import { buildTrendOption, type TrendPoint } from './trendOption'

const theme: ChartTheme = {
  axis: 'AXIS',
  grid: 'GRID',
  series: ['LINE', 'S2', 'S3', 'S4', 'S5', 'S6'],
  band: 'BAND',
  bandLine: 'BANDLINE',
  out: 'ALARM',
  event: 'EVENT',
  zoneWarn: 'ZW',
  zoneDanger: 'ZD',
  tooltipBg: 'TB',
  tooltipFg: 'TF',
  font: 'FONT',
}

const opts = {
  name: 'Glukose',
  unitLabel: 'mg/dL',
  formatValue: (v: number) => String(v),
  formatDate: (d: string) => d,
  labels: {
    position: (status: ReferenceStatus) => ({ within: 'im Bereich', above: 'über', below: 'unter', unknown: 'uneindeutig', no_reference: 'ohne Referenz', different: 'abweichend' })[status],
    reference: 'Referenz',
  },
}

const point = (id: string, date: string, valueNum: number | null, extra: Partial<TrendPoint> = {}): TrendPoint => ({
  id, date, valueNum, refLow: 70, refHigh: 99, out: null, ...extra,
})

type AnySeries = { id?: string; stack?: string; areaStyle?: { color?: string; opacity?: number }; data?: unknown[]; markLine?: { data?: unknown[]; lineStyle?: { type?: string; color?: string } }; smooth?: boolean; lineStyle?: { width?: number; color?: string } }

function seriesOf(option: ReturnType<typeof buildTrendOption>): AnySeries[] {
  return option.series as AnySeries[]
}

describe('buildTrendOption', () => {
  it('draws the reference band as stacked area when both bounds exist', () => {
    const option = buildTrendOption([point('a', '2024-01-01', 90), point('b', '2025-01-01', 110, { out: 'H' })], theme, opts)
    const series = seriesOf(option)
    const base = series.find((s) => s.id === 'ref-base')!
    const band = series.find((s) => s.id === 'ref-band')!
    expect(base.stack).toBe('ref')
    expect(band.stack).toBe('ref')
    expect(base.areaStyle?.opacity).toBe(0)
    expect(band.areaStyle?.color).toBe('BAND')
    expect(band.data).toEqual([
      ['2024-01-01T12:00:00', 29],
      ['2025-01-01T12:00:00', 29],
    ])
    expect((option.xAxis as { type: string }).type).toBe('time')
    const value = series.find((s) => s.id === 'value')!
    expect(value.smooth).toBe(false)
    expect(value.lineStyle).toEqual({ color: 'LINE', width: 2 })
    expect(value.markLine).toBeUndefined()
  })

  it('draws only a dashed edge (markLine) for a half range', () => {
    const option = buildTrendOption(
      [point('a', '2024-01-01', 180, { refLow: null, refHigh: 200 }), point('b', '2025-01-01', 220, { refLow: null, refHigh: 200, out: 'H' })],
      theme,
      opts,
    )
    const series = seriesOf(option)
    expect(series.find((s) => s.id === 'ref-band')).toBeUndefined()
    const value = series.find((s) => s.id === 'value')!
    expect(value.markLine?.data).toEqual([{ yAxis: 200 }])
    expect(value.markLine?.lineStyle).toMatchObject({ type: 'dashed', color: 'BANDLINE' })
  })

  it('keeps the printed reference bounds inside the y-axis range (invisible helper series)', () => {
    const option = buildTrendOption(
      [point('a', '2024-01-01', 150, { refLow: null, refHigh: 116, out: 'H' }), point('b', '2025-01-01', 160, { refLow: null, refHigh: 116, out: 'H' })],
      theme,
      opts,
    )
    const extent = seriesOf(option).find((s) => s.id === 'ref-extent') as AnySeries & { silent?: boolean }
    expect(extent.silent).toBe(true)
    expect(extent.lineStyle).toMatchObject({ width: 0 })
    expect(extent.data).toEqual([
      ['2024-01-01T12:00:00', 116],
      ['2024-01-01T12:00:00', 116],
    ])
    const banded = buildTrendOption([point('a', '2024-01-01', 120, { out: 'H' })], theme, opts)
    expect(seriesOf(banded).find((s) => s.id === 'ref-extent')!.data).toEqual([
      ['2024-01-01T12:00:00', 70],
      ['2024-01-01T12:00:00', 99],
    ])
    const noRef = buildTrendOption([point('a', '2024-01-01', 120, { refLow: null, refHigh: null })], theme, opts)
    expect(seriesOf(noRef).find((s) => s.id === 'ref-extent')).toBeUndefined()
  })

  it('marks out-of-range points with a larger ring in the line colour, never the alarm colour', () => {
    const option = buildTrendOption(
      [point('a', '2024-01-01', 90), point('b', '2025-01-01', 110, { out: 'H' }), point('c', '2026-01-01', 95, { refLow: null, refHigh: null })],
      theme,
      opts,
    )
    const value = seriesOf(option).find((s) => s.id === 'value')!
    const data = value.data as Array<{ symbolSize: number; symbol?: string; itemStyle: { color: string } }>
    expect(data[0]).toMatchObject({ symbolSize: 7, itemStyle: { color: 'LINE' } })
    expect(data[1]).toMatchObject({ symbolSize: 9, symbol: 'emptyCircle', itemStyle: { color: 'LINE' } })
    expect(data[2].itemStyle.color).toBe('AXIS') // without reference
    expect(JSON.stringify(option)).not.toContain('ALARM')
  })

  it('skips text values, filters by date and builds an escaped tooltip', () => {
    const option = buildTrendOption(
      [point('a', '2020-01-01', 80), point('t', '2024-06-01', null), point('b', '2025-01-01', 110, { out: 'H', labName: '<Labor>' })],
      theme,
      { ...opts, minDate: '2021-01-01' },
    )
    const value = seriesOf(option).find((s) => s.id === 'value')!
    expect(value.data).toHaveLength(1)
    const formatter = (option.tooltip as { formatter: (p: unknown) => string }).formatter
    const html = formatter({ seriesId: 'value', dataIndex: 0 })
    expect(html).toContain('110 mg/dL')
    expect(html).toContain('Referenz: 70–99')
    expect(html).toContain('über')
    expect(html).toContain('&lt;Labor&gt;')
    expect(formatter({ seriesId: 'ref-band', dataIndex: 0 })).toBe('')
  })

  it('uses the reported comparison and inclusive bound for a qualified result', () => {
    const option = buildTrendOption([point('a', '2025-01-01', 10, {
      comparator: '>', refLow: null, refHigh: 15, refComparator: '<=', referenceStatus: 'unknown',
    })], theme, opts)
    const formatter = (option.tooltip as { formatter: (p: unknown) => string }).formatter
    const html = formatter({ seriesId: 'value', dataIndex: 0 })
    expect(html).toContain('≤ 15')
    expect(html).toContain('uneindeutig')
    expect(html).not.toContain('im Bereich')
  })
})
