/**
 * Vital-sign chart (docs/design.md §6): time axis (never categories), straight lines, horizontal grid only,
 * single-line legend on top. Blood pressure: SYS `--chart-1`, DIA `--chart-2`, pulse `--chart-3` on its own,
 * labelled axis. Single types use the person colour; compared persons get theirs (`--person-n`).
 * Day/week/month buckets show the mean with min–max and count in the tooltip. No thresholds or zones.
 */
import type { TFunction } from 'i18next'
import type { EChartsOption, LineSeriesOption } from 'echarts'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, personChartColor, useChartTheme, type ChartTheme } from '@/core/charts'
import { formatDate, formatDateTime, formatNumber } from '@/core/format'
import type { Bucket, Series, VitalSlug } from './api'
import { DECIMALS, TYPE_UNIT } from './format'

export interface ChartSeriesInput {
  label: string
  series: Series
  /** person colour token (`person-3`) or `#hex`; null = design series colours */
  color?: string | null
}

export interface VitalsChartProps {
  type: VitalSlug
  bucket: Bucket
  main: ChartSeriesInput
  compare?: ChartSeriesInput[]
  selectedId?: string | null
  onSelect?: (measurementId: string) => void
  height?: number
}

interface PointDatum {
  value: [string, number]
  id: string | null
  min: number | null
  max: number | null
  n: number
  symbolSize?: number
  itemStyle?: { borderColor: string; borderWidth: number }
}

function resolveColor(color: string | null | undefined, theme: ChartTheme, fallback: string): string {
  if (!color) return fallback
  if (color.startsWith('#')) return color
  const match = /^person-(\d)$/.exec(color)
  return match ? personChartColor(Number(match[1]) - 1) : fallback
}

function lineSeries(
  name: string,
  points: Series['components'][number]['points'],
  color: string,
  theme: ChartTheme,
  opts: { axisIndex?: number; selectedId?: string | null; raw: boolean },
): LineSeriesOption {
  const data: PointDatum[] = points.map((p) => ({
    value: [p.t, p.v],
    id: p.id,
    min: p.min,
    max: p.max,
    n: p.n,
    ...(opts.selectedId && p.id === opts.selectedId
      ? { symbolSize: 11, itemStyle: { borderColor: theme.tooltipFg, borderWidth: 2 } }
      : {}),
  }))
  return {
    type: 'line',
    name,
    data: data as unknown as LineSeriesOption['data'],
    xAxisIndex: opts.axisIndex ?? 0,
    yAxisIndex: opts.axisIndex ?? 0,
    smooth: false,
    showSymbol: true,
    symbol: 'circle',
    symbolSize: opts.raw ? 5 : 7,
    lineStyle: { width: 2, color },
    itemStyle: { color },
    emphasis: { focus: 'series' },
    connectNulls: false,
  }
}

export function buildChartOption(props: VitalsChartProps, theme: ChartTheme, t: TFunction): EChartsOption {
  const { type, bucket, main, compare = [], selectedId } = props
  const raw = bucket === 'raw'
  const decimals = DECIMALS[type]
  const unit = TYPE_UNIT[type]
  const series: LineSeriesOption[] = []
  const byKey = Object.fromEntries(main.series.components.map((c) => [c.key, c.points]))
  // blood pressure: the pulse gets its own panel below (same time axis) instead of a second y-axis
  const pulsePanel = type === 'bp' && (byKey.pulse ?? []).length > 0
  if (type === 'bp') {
    series.push(lineSeries(t('vitals:components.systolic'), byKey.systolic ?? [], theme.series[0], theme, { selectedId, raw }))
    series.push(lineSeries(t('vitals:components.diastolic'), byKey.diastolic ?? [], theme.series[1], theme, { selectedId, raw }))
    if (pulsePanel) {
      series.push(lineSeries(t('vitals:components.pulse'), byKey.pulse ?? [], theme.series[2], theme, { axisIndex: 1, selectedId, raw }))
    }
  } else {
    const mainColor = resolveColor(compare.length ? main.color : null, theme, theme.series[0])
    series.push(lineSeries(main.label, main.series.components[0]?.points ?? [], mainColor, theme, { selectedId, raw }))
    compare.forEach((item, index) => {
      const color = resolveColor(item.color, theme, theme.series[(index + 1) % theme.series.length])
      series.push(lineSeries(item.label, item.series.components[0]?.points ?? [], color, theme, { raw }))
    })
  }
  const number = (v: number, digits = decimals) => formatNumber(v, digits)
  const axisLabel = { color: theme.axis, fontFamily: theme.font }
  const yAxis: EChartsOption['yAxis'] = [
    {
      type: 'value',
      name: unit,
      nameTextStyle: { color: theme.axis },
      scale: true,
      axisLabel: { ...axisLabel, formatter: (v: number) => number(v, 0) },
      splitLine: { show: true, lineStyle: { color: theme.grid } },
    },
  ]
  const times = series.flatMap((s) => (s.data as unknown as PointDatum[]).map((d) => new Date(d.value[0]).getTime()))
  const timeAxis = (gridIndex: number, labels: boolean) => ({
    type: 'time' as const,
    gridIndex,
    min: times.length ? Math.min(...times) : undefined,
    max: times.length ? Math.max(...times) : undefined,
    axisLabel: { ...axisLabel, show: labels, hideOverlap: true },
    axisLine: { lineStyle: { color: theme.axis } },
    axisTick: { show: labels },
    splitLine: { show: false },
  })
  const xAxis: EChartsOption['xAxis'] = [timeAxis(0, !pulsePanel)]
  let grid: EChartsOption['grid'] = { left: 52, right: 20, top: 44, bottom: 52 }
  if (pulsePanel) {
    yAxis.push({
      type: 'value',
      gridIndex: 1,
      name: `${t('vitals:components.pulse')} (/min)`,
      nameTextStyle: { color: theme.axis },
      scale: true,
      splitNumber: 2,
      axisLabel: { ...axisLabel, formatter: (v: number) => number(v, 0) },
      splitLine: { show: true, lineStyle: { color: theme.grid } },
    })
    xAxis.push(timeAxis(1, true))
    grid = [
      { left: 52, right: 20, top: 44, height: '52%' },
      { left: 52, right: 20, top: '76%', bottom: 40 },
    ]
  }
  return {
    animation: true,
    textStyle: { fontFamily: theme.font },
    grid,
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: { type: 'scroll', top: 0, textStyle: { color: theme.axis }, icon: 'roundRect' },
    tooltip: {
      trigger: 'axis',
      backgroundColor: theme.tooltipBg,
      borderColor: theme.grid,
      textStyle: { color: theme.tooltipFg },
      formatter: (params: unknown) => {
        const list = (Array.isArray(params) ? params : [params]) as Array<{ seriesName: string; marker: string; data: PointDatum; seriesIndex: number }>
        if (!list.length) return ''
        const first = list[0].data
        const when = raw ? formatDateTime(first.value[0]) : formatDate(first.value[0])
        const lines = list.map((p) => {
          const d = p.data
          const unitText = type === 'bp' && p.seriesName === t('vitals:components.pulse') ? '/min' : unit
          const digits = type === 'bp' && p.seriesName === t('vitals:components.pulse') ? 0 : decimals
          let text = `${p.marker}${p.seriesName}: <b>${number(d.value[1], raw ? digits : Math.max(digits, 1))}</b> ${unitText}`
          if (!raw && d.min !== null && d.max !== null) {
            text += ` <span>(${number(d.min, digits)}–${number(d.max, digits)}, ${t('vitals:chart.count', { count: d.n })})</span>`
          }
          return text
        })
        const header = raw ? when : `${t(`vitals:chart.bucketLabel.${bucket}`)} ${when}`
        return [header, ...lines].join('<br/>')
      },
    },
    xAxis,
    yAxis,
    dataZoom: [{ type: 'inside', xAxisIndex: pulsePanel ? [0, 1] : [0] }],
    series,
  }
}

export function VitalsChart(props: VitalsChartProps) {
  const { t } = useTranslation('vitals')
  const theme = useChartTheme()
  const option = useMemo(() => buildChartOption(props, theme, t), [props, theme, t])
  // EChart binds handlers once at init: keep the callback in a ref so it never goes stale
  const onSelect = useRef(props.onSelect)
  onSelect.current = props.onSelect
  const onEvents = useMemo(
    () => ({
      click: (params: unknown) => {
        const id = (params as { data?: PointDatum }).data?.id
        if (id) onSelect.current?.(id)
      },
    }),
    [],
  )
  const empty = props.main.series.components.every((c) => c.points.length === 0) && !(props.compare ?? []).some((c) => c.series.components.some((x) => x.points.length))
  if (empty) return <p className="muted small vit-chart-empty">{t('chart.empty')}</p>
  return (
    <EChart
      option={option}
      height={props.height ?? (props.type === 'bp' ? 400 : 340)}
      className="vit-chart"
      ariaLabel={t('chart.aria', { type: t(`types.${props.type}`) })}
      onEvents={onEvents}
    />
  )
}
