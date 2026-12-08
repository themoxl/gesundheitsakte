/**
 * Pure ECharts option builder for lab trends (docs/design.md §6 "Laborverlauf", Designsystem bandLine):
 * - time axis, straight line in --chart-1 (2 px), points 7 px
 * - reference band = stacked area: invisible base (lower bound) + span in --chart-band, dashed edges
 * - half range ("bis 129") = one dashed edge (markLine), no band
 * - points outside the printed range: same colour, larger hollow ring (9 px) – never the alarm colour
 * - points without reference: --chart-axis
 */
import type { EChartsOption } from 'echarts'
import type { ChartTheme } from '@/core/charts'
import { rangeLabel, referenceStatus, type RangeLike, type ReferenceStatus } from '../units'

export interface TrendPoint extends RangeLike {
  id: string
  date: string // YYYY-MM-DD
  valueNum: number | null
  comparator?: string | null
  unit?: string | null
  referenceStatus?: ReferenceStatus
  out?: 'H' | 'L' | '!' | null
  labName?: string | null
}

export interface TrendLabels {
  position: (status: ReferenceStatus) => string
  reference: string
}

export interface TrendOptions {
  name: string
  unitLabel: string
  labels: TrendLabels
  formatValue: (value: number) => string
  formatDate: (date: string) => string
  selectedId?: string | null
  minDate?: string | null
}

const escapeHtml = (text: string) =>
  text.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] ?? c)

const time = (date: string) => `${date}T12:00:00`

export const VALUE_SERIES_ID = 'value'
export const REF_EXTENT_SERIES_ID = 'ref-extent'

export function buildTrendOption(points: TrendPoint[], theme: ChartTheme, opts: TrendOptions): EChartsOption {
  const numeric = points.filter((p) => p.valueNum !== null && (!opts.minDate || p.date >= opts.minDate))
  const line = theme.series[0]
  const banded = numeric.filter((p) => p.refLow !== null && p.refHigh !== null)
  const series: NonNullable<EChartsOption['series']> = []

  if (banded.length > 0) {
    series.push(
      {
        id: 'ref-base',
        type: 'line',
        stack: 'ref',
        silent: true,
        symbol: 'none',
        smooth: false,
        data: banded.map((p) => [time(p.date), p.refLow]),
        lineStyle: { color: theme.bandLine, type: 'dashed', width: 1 },
        areaStyle: { opacity: 0 },
        tooltip: { show: false },
        z: 1,
      },
      {
        id: 'ref-band',
        type: 'line',
        stack: 'ref',
        silent: true,
        symbol: 'none',
        smooth: false,
        data: banded.map((p) => [time(p.date), (p.refHigh as number) - (p.refLow as number)]),
        lineStyle: { color: theme.bandLine, type: 'dashed', width: 1 },
        areaStyle: { color: theme.band, opacity: 1 },
        tooltip: { show: false },
        z: 1,
      },
    )
  }

  // half ranges (only an upper or only a lower bound): one dashed edge per distinct bound
  const edges = new Set<number>()
  if (banded.length === 0) {
    for (const p of numeric) {
      if (p.refHigh !== null && p.refLow === null) edges.add(p.refHigh)
      if (p.refLow !== null && p.refHigh === null) edges.add(p.refLow)
    }
  }

  // ECharts derives the y-axis range from the data only; markLine edges (half ranges) are ignored. An invisible,
  // silent helper series keeps every printed bound inside the (still nicely rounded) axis range.
  const bounds = numeric.flatMap((p) => [p.refLow, p.refHigh]).filter((b): b is number => b !== null && Number.isFinite(b))
  if (bounds.length > 0 && numeric.length > 0) {
    const at = time(numeric[0].date)
    series.push({
      id: REF_EXTENT_SERIES_ID,
      type: 'line',
      silent: true,
      symbol: 'none',
      lineStyle: { opacity: 0, width: 0 },
      tooltip: { show: false },
      data: [
        [at, Math.min(...bounds)],
        [at, Math.max(...bounds)],
      ],
      z: 0,
    })
  }

  series.push({
    id: VALUE_SERIES_ID,
    name: opts.name,
    type: 'line',
    smooth: false,
    showSymbol: true,
    symbol: 'circle',
    symbolSize: 7,
    lineStyle: { color: line, width: 2 },
    itemStyle: { color: line },
    z: 3,
    data: numeric.map((p) => {
      const hasRef = p.refLow !== null || p.refHigh !== null
      const selected = p.id === opts.selectedId
      if (p.out === 'H' || p.out === 'L') {
        return {
          value: [time(p.date), p.valueNum],
          symbol: 'emptyCircle',
          symbolSize: selected ? 12 : 9,
          itemStyle: { color: line, borderColor: line, borderWidth: 2 },
        }
      }
      return {
        value: [time(p.date), p.valueNum],
        symbolSize: selected ? 10 : 7,
        itemStyle: { color: hasRef ? line : theme.axis },
      }
    }),
    markLine:
      edges.size > 0
        ? {
            silent: true,
            symbol: 'none',
            label: { show: false },
            lineStyle: { color: theme.bandLine, type: 'dashed', width: 1 },
            data: [...edges].map((y) => ({ yAxis: y })),
          }
        : undefined,
  })

  const labels = opts.labels
  return {
    animationDuration: 200,
    textStyle: { fontFamily: theme.font, color: theme.axis },
    grid: { left: 52, right: 20, top: 24, bottom: 36 },
    tooltip: {
      trigger: 'item',
      backgroundColor: theme.tooltipBg,
      borderColor: theme.grid,
      textStyle: { color: theme.tooltipFg },
      formatter: (raw: unknown) => {
        const params = raw as { seriesId?: string; dataIndex?: number }
        if (params.seriesId !== VALUE_SERIES_ID || params.dataIndex === undefined) return ''
        const p = numeric[params.dataIndex]
        if (!p) return ''
        const value = `${p.comparator ?? ''}${opts.formatValue(p.valueNum as number)}${opts.unitLabel ? ` ${opts.unitLabel}` : ''}`
        const reference = rangeLabel(p, opts.formatValue)
        const position = labels.position(referenceStatus(p))
        const lines = [
          `<strong>${escapeHtml(value)}</strong>`,
          reference ? `${escapeHtml(labels.reference)}: ${escapeHtml(reference)}` : '',
          escapeHtml(position),
          escapeHtml([opts.formatDate(p.date), p.labName ?? ''].filter(Boolean).join(' · ')),
        ]
        return lines.filter(Boolean).join('<br/>')
      },
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: theme.axis } },
      axisLabel: { color: theme.axis },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      name: opts.unitLabel || undefined,
      nameTextStyle: { color: theme.axis },
      axisLabel: { color: theme.axis, formatter: (v: number) => opts.formatValue(v) },
      splitLine: { lineStyle: { color: theme.grid } },
    },
    series,
  }
}
