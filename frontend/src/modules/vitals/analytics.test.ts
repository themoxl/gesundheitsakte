import { describe, expect, it } from 'vitest'
import { chartTheme } from '@/core/charts'
import { coverageStrip, describe as summarize, hasGap, primaryPoints, withGaps } from './analytics'
import { rangeStart } from './format'
import type { SeriesPoint } from './api'
import { fakeSeries } from './testFixtures'
import { buildChartOption } from './VitalsChart'

const points: SeriesPoint[] = [
  { t: '2026-10-25T12:00:00Z', v: 60, min: 55, max: 65, n: 1, id: null },
  { t: '2026-10-28T12:00:00Z', v: 80, min: 70, max: 90, n: 3, id: null },
]

describe('descriptive vital statistics', () => {
  it('uses the number of underlying observations, not the number of daily means', () => {
    expect(summarize(points)).toEqual({ count: 4, mean: 75, min: 55, max: 90 })
    expect(summarize([])).toBeNull()
    expect(summarize(primaryPoints(fakeSeries('bp')))?.count).toBe(1) // not SYS + DIA + pulse
  })
  it('shows missing days without inventing measurement values', () => {
    expect(withGaps(points, 'day').map((p) => p.v)).toEqual([60, null, 80])
    expect(hasGap('2026-01-01T12:00:00Z', '2026-03-01T12:00:00Z', 'month')).toBe(true)
    expect(hasGap('2026-01-01T12:00:00Z', '2026-02-01T12:00:00Z', 'month')).toBe(false)
    expect(coverageStrip(points, '2026-10-24', '2026-10-30').map((d) => d.count)).toEqual([0, 1, 0, 0, 3, 0, 0])
    expect(rangeStart(7, new Date('2026-10-30T12:00:00'))).toBe('2026-10-24')
  })
  it('shows actual bucket extrema as independent ranges and gaps between averaged observations', () => {
    const series = fakeSeries('pulse')
    series.components[0].points = points
    const t = ((key: string) => key) as never
    const option = buildChartOption({ type: 'pulse', bucket: 'day', main: { label: 'Demo', series } }, chartTheme(), t)
    const lines = option.series as Array<{ data: unknown[] }>
    expect(lines).toHaveLength(2)
    expect(lines[0].data).toEqual(expect.arrayContaining([expect.objectContaining({ value: expect.arrayContaining([null]), id: null })]))
    expect(lines[1].data).toEqual([[points[0].t, 55], [points[0].t, 65], [points[0].t, null], [points[1].t, 70], [points[1].t, 90], [points[1].t, null]])
    expect((option.dataZoom as unknown[])).toHaveLength(2)
  })
})
