/**
 * Fever curve (docs/design.md §6): temperature line (`--chart-1`), administrations as vertical dashed marks
 * (`--chart-event`, a second distinct medication `--chart-2`), symptoms as rows below on the same time axis.
 * Real time axis, straight lines, horizontal grid lines only. No zones and no thresholds (none sourced).
 */
import type { EChartsOption } from 'echarts'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme, type ChartTheme } from '@/core/charts'
import { formatDateTime, formatNumber } from '@/core/format'
import type { Administration, Reading, Symptom } from './api'

export interface FeverChartProps {
  startedAt: string
  endedAt: string | null
  readings: Reading[]
  administrations: Administration[]
  symptoms: Symptom[]
  now?: number
  onSelect?: (kind: 'reading' | 'symptom', id: string) => void
}

const ROW = 26

/** Colour per distinct medication label: first = event colour, second = chart-2, then further series. */
export function medicationColors(administrations: Administration[], theme: ChartTheme): Map<string, string> {
  const colors = new Map<string, string>()
  for (const item of administrations) {
    if (colors.has(item.medicationLabel)) continue
    const index = colors.size
    colors.set(item.medicationLabel, index === 0 ? theme.event : theme.series[index % theme.series.length])
  }
  return colors
}

function shortLabel(label: string): string {
  return label.length > 14 ? `${label.slice(0, 13)}…` : label
}

export function buildFeverOption(
  props: FeverChartProps,
  theme: ChartTheme,
  labels: { temperature: string; symptoms: string; administration: string },
): EChartsOption {
  const { readings, administrations, symptoms } = props
  const times = [
    new Date(props.startedAt).getTime(),
    ...readings.map((r) => new Date(r.at).getTime()),
    ...administrations.map((a) => new Date(a.at).getTime()),
    ...symptoms.map((s) => new Date(s.at).getTime()),
  ]
  const end = props.endedAt ? new Date(props.endedAt).getTime() : (props.now ?? Date.now())
  const min = Math.min(...times)
  const max = Math.max(end, ...times)
  const rows = Array.from(new Set(symptoms.map((s) => s.display)))
  const colors = medicationColors(administrations, theme)
  const tempHeight = 220
  const symptomTop = 60 + tempHeight + 44
  const axisLabel = { color: theme.axis, fontFamily: theme.font }
  const xAxisBase = {
    type: 'time' as const,
    min,
    max,
    axisLine: { lineStyle: { color: theme.axis } },
    axisLabel,
    splitLine: { show: false },
  }
  const option: EChartsOption = {
    color: theme.series,
    textStyle: { fontFamily: theme.font },
    legend: {
      type: 'scroll',
      top: 0,
      left: 0,
      textStyle: { color: theme.axis },
      data: rows.length ? [labels.temperature, labels.symptoms] : [labels.temperature],
    },
    tooltip: {
      trigger: 'item',
      renderMode: 'richText',
      backgroundColor: theme.tooltipBg,
      borderColor: theme.grid,
      textStyle: { color: theme.tooltipFg },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 52, right: 24, top: 60, height: tempHeight },
      ...(rows.length ? [{ left: 52, right: 24, top: symptomTop, height: rows.length * ROW }] : []),
    ],
    xAxis: [
      { ...xAxisBase, gridIndex: 0 },
      ...(rows.length ? [{ ...xAxisBase, gridIndex: 1 }] : []),
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        scale: true,
        name: '°C',
        nameTextStyle: { color: theme.axis },
        axisLabel: { ...axisLabel, formatter: (value: number) => formatNumber(value, 1) },
        splitLine: { show: true, lineStyle: { color: theme.grid } },
      },
      ...(rows.length
        ? [
            {
              type: 'category' as const,
              gridIndex: 1,
              data: rows,
              inverse: true,
              axisLabel,
              axisTick: { show: false },
              axisLine: { show: false },
              splitLine: { show: true, lineStyle: { color: theme.grid } },
            },
          ]
        : []),
    ],
    series: [
      {
        name: labels.temperature,
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        smooth: false,
        showSymbol: true,
        symbolSize: 7,
        lineStyle: { width: 2, color: theme.series[0] },
        itemStyle: { color: theme.series[0] },
        data: readings.map((r) => ({ value: [new Date(r.at).getTime(), r.value], id: r.id })),
        tooltip: {
          formatter: (params: unknown) => {
            const p = params as { value: [number, number] }
            return `${formatNumber(p.value[1], 1)} °C\n${formatDateTime(new Date(p.value[0]))}`
          },
        },
        markLine: {
          symbol: ['none', 'none'],
          silent: false,
          animation: false,
          data: administrations.map((item) => {
            const color = colors.get(item.medicationLabel) ?? theme.event
            return {
              name: item.medicationLabel,
              xAxis: new Date(item.at).getTime(),
              lineStyle: { color, type: 'dashed' as const, width: 1.5 },
              label: { show: true, position: 'end' as const, formatter: shortLabel(item.medicationLabel), color },
            }
          }),
          tooltip: {
            formatter: (params: unknown) => {
              const p = params as { name: string; value: number }
              return `${labels.administration}: ${p.name}\n${formatDateTime(new Date(p.value))}`
            },
          },
        },
      },
      ...(rows.length
        ? [
            {
              name: labels.symptoms,
              type: 'scatter' as const,
              xAxisIndex: 1,
              yAxisIndex: 1,
              itemStyle: { color: theme.series[2] },
              symbolSize: (value: unknown) => {
                const level = (value as [number, string, number | null])[2]
                return 8 + (level ?? 1) * 4
              },
              label: {
                show: true,
                position: 'right' as const,
                color: theme.axis,
                formatter: (params: unknown) => {
                  const level = (params as { value: [number, string, number | null] }).value[2]
                  return level === null ? '' : `${level}`
                },
              },
              data: symptoms.map((s) => ({ value: [new Date(s.at).getTime(), s.display, s.intensity], id: s.id })),
              tooltip: {
                formatter: (params: unknown) => {
                  const p = params as { value: [number, string, number | null] }
                  const level = p.value[2] === null ? '' : ` · ${p.value[2]}/3`
                  return `${p.value[1]}${level}\n${formatDateTime(new Date(p.value[0]))}`
                },
              },
            },
          ]
        : []),
    ],
  }
  return option
}

export function feverChartHeight(symptoms: Symptom[]): number {
  const rows = new Set(symptoms.map((s) => s.display)).size
  return 60 + 220 + 40 + (rows ? 44 + rows * ROW : 0)
}

export function FeverChart(props: FeverChartProps) {
  const { t } = useTranslation('episodes')
  const theme = useChartTheme()
  const { onSelect } = props
  const option = useMemo(
    () => buildFeverOption(props, theme, { temperature: t('chart.temperature'), symptoms: t('chart.symptoms'), administration: t('chart.administration') }),
    [props.readings, props.administrations, props.symptoms, props.startedAt, props.endedAt, props.now, theme, t],
  )
  return (
    <EChart
      option={option}
      height={feverChartHeight(props.symptoms)}
      ariaLabel={t('detail.chartAria')}
      className="epi-chart"
      onEvents={{
        click: (params) => {
          const p = params as { seriesType?: string; data?: { id?: string } }
          if (!p.data?.id || !onSelect) return
          onSelect(p.seriesType === 'scatter' ? 'symptom' : 'reading', p.data.id)
        },
      }}
    />
  )
}
