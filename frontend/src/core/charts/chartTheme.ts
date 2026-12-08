/**
 * Chart colours from the design tokens (docs/design.md §6). All `--chart-*` tokens are literal #hex/rgba()
 * values so ECharts can use them. Read at runtime; re-read on window event `design-gewechselt`.
 */
export interface ChartTheme {
  axis: string
  grid: string
  series: string[]
  band: string
  bandLine: string
  out: string
  event: string
  zoneWarn: string
  zoneDanger: string
  tooltipBg: string
  tooltipFg: string
  font: string
}

const v = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()

export const chartTheme = (): ChartTheme => ({
  axis: v('--chart-axis'),
  grid: v('--chart-grid'),
  series: [1, 2, 3, 4, 5, 6].map((i) => v(`--chart-${i}`)),
  band: v('--chart-band'),
  bandLine: v('--chart-band-line'),
  out: v('--chart-out'),
  event: v('--chart-event'),
  zoneWarn: v('--chart-zone-warn'),
  zoneDanger: v('--chart-zone-danger'),
  tooltipBg: v('--chart-tooltip-bg'),
  tooltipFg: v('--chart-tooltip-fg'),
  font: v('--font'),
})

/** Person colour for multi-person charts: `--person-1` … `--person-6` resolved to a literal value. */
export const personChartColor = (index: number): string => {
  const raw = v(`--person-${((index % 6) + 6) % 6 + 1}`)
  const match = /^var\((--[\w-]+)\)$/.exec(raw)
  return match ? v(match[1]) : raw
}

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
