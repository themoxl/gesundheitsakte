import type { EChartsOption, LineSeriesOption, ScatterSeriesOption } from 'echarts'
import type { TFunction } from 'i18next'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme, type ChartTheme } from '@/core/charts'
import { formatDate, formatNumber } from '@/core/format'
import { daysIn, dayTime, groupEcg, METRICS, type DailyMetrics, type DatePeriod, type DayPoint, type EcgTrend } from './model'
import { groupJournalDays, journalRangeBands, type JournalEvent } from './journal'

type Datum = { value: [number, number | null]; day: string; name: string; unit?: string; point?: DayPoint; ecgCount?: number; reported?: boolean; journalCount?: number; journalKinds?: string[] }
const DAY = 86_400_000
type Zoom = { start: number; end: number }
type Annotations = { events?: JournalEvent[]; range?: DatePeriod | null }
const TRACKS = [
  { key: 'bp', unit: 'mmHg', keys: ['systolic', 'diastolic'] as const },
  { key: 'pulse', unit: '/min', keys: ['pulse', 'restingPulse'] as const },
  { key: 'spo2', unit: '%', keys: ['spo2'] as const },
  { key: 'respiratoryRate', unit: '/min', keys: ['respiratoryRate'] as const },
  { key: 'temperature', unit: '°C', keys: ['temperature'] as const },
  { key: 'weight', unit: 'kg', keys: ['weight'] as const },
  { key: 'height', unit: 'cm', keys: ['height'] as const },
  { key: 'bmi', unit: 'kg/m²', keys: ['bmi'] as const },
  { key: 'ecg', unit: '', keys: [] as const },
  { key: 'journal', unit: '', keys: [] as const },
]

function activeTracks(metrics: DailyMetrics, exams: EcgTrend[], events: JournalEvent[]) {
  return TRACKS.filter((track) => track.keys.some((key) => metrics[key].length > 0) ||
    (track.key === 'pulse' && exams.some((exam) => exam.heartRateBpm !== null)) || (track.key === 'ecg' && exams.length > 0) ||
    (track.key === 'journal' && events.length > 0))
}

/** Event rows take less height than numeric tracks; keep spacing consistent when both are shown. */
function trackLayout(panels: ReturnType<typeof activeTracks>) {
  let nextTop = 48
  const tracks = panels.map((panel) => {
    const height = panel.keys.length === 0 ? 42 : 96
    const top = nextTop
    nextTop += height + 37
    return { top, height }
  })
  return { tracks, height: nextTop - 37 + 61 }
}

function renderTooltip(params: unknown, t: TFunction) {
  const items = (Array.isArray(params) ? params : [params]) as { data?: Datum }[]
  const points = items.map((item) => item.data).filter((datum): datum is Datum => Boolean(datum?.day && datum.value?.[1] !== null))
  const date = points[0]?.day
  if (!date) return ''
  return [formatDate(date), ...points.map((datum) => {
    if (datum.ecgCount != null) return `${datum.name}: ${formatNumber(datum.ecgCount, 0)}`
    if (datum.journalCount != null) return `${datum.name}: ${formatNumber(datum.journalCount, 0)}${datum.journalKinds?.length ? `\n  ${datum.journalKinds.map((kind) => t(`journal.kinds.${kind}`)).join(' · ')}` : ''}`
    if (datum.reported) return `${datum.name}: ${formatNumber(datum.value[1])} ${datum.unit}`
    const point = datum.point
    return point ? `${datum.name}: Ø ${formatNumber(point.mean, 1)} ${datum.unit}\n  ${t('range')}: ${formatNumber(point.low, 1)}–${formatNumber(point.high, 1)} · n=${point.count}` : ''
  })].filter(Boolean).join('\n')
}

type MarkArea = NonNullable<LineSeriesOption['markArea']>

/** Use the calendar-day edges in the synthetic (UTC) chart axis. No time of day is inferred. */
function area(period: DatePeriod, color: string, opacity: number): NonNullable<MarkArea['data']>[number] {
  return [{ xAxis: dayTime(period.from) - DAY / 2, itemStyle: { color, opacity } }, { xAxis: dayTime(period.to) + DAY / 2 }]
}

export function buildTrendChart(metrics: DailyMetrics, exams: EcgTrend[], period: DatePeriod, chosen: string, theme: ChartTheme, t: TFunction, zoom?: Zoom, annotations: Annotations = {}): EChartsOption {
  const days = daysIn(period)
  const events = annotations.events ?? []
  const panels = activeTracks(metrics, exams, events)
  const layout = trackLayout(panels)
  const pulseIndex = panels.findIndex((panel) => panel.key === 'pulse')
  const eventIndex = panels.findIndex((panel) => panel.key === 'ecg')
  const journalIndex = panels.findIndex((panel) => panel.key === 'journal')
  const min = dayTime(period.from) - DAY / 2
  const max = dayTime(period.to) + DAY / 2
  const axisLabel = { color: theme.axis, hideOverlap: true, fontFamily: theme.font }
  const eventDays = [...groupEcg(exams).keys()].sort()
  const markerLines = eventDays.length <= 20 ? eventDays.map((day) => ({ xAxis: dayTime(day), lineStyle: { color: theme.event, opacity: .35, type: 'dashed' as const } })) : []
  const markLine = { silent: true, symbol: 'none' as const, label: { show: false }, data: [...markerLines, { xAxis: dayTime(chosen), lineStyle: { color: theme.axis, width: 1.5, type: 'solid' as const } }] }
  const selectedBands = annotations.range ? [area(annotations.range, theme.axis, .15)] : []
  const markSelection: MarkArea = { silent: true, label: { show: false }, data: selectedBands }
  const markers = { markLine, ...(selectedBands.length ? { markArea: markSelection } : {}) }
  const series: (LineSeriesOption | ScatterSeriesOption)[] = []
  panels.forEach((panel, index) => {
    panel.keys.filter((key) => metrics[key].length > 0).forEach((key, lineIndex) => {
      const metric = METRICS.find((item) => item.key === key)!
      const byDay = new Map(metrics[key].map((point) => [point.day, point]))
      const name = t(`metrics.${key}`)
      const points: Datum[] = days.map((day) => ({ value: [dayTime(day), byDay.get(day)?.mean ?? null], day, name, unit: metric.unit, point: byDay.get(day) }))
      series.push({ type: 'line', name, xAxisIndex: index, yAxisIndex: index, showSymbol: true, symbolSize: 5,
        smooth: false, connectNulls: false, data: points, lineStyle: { width: 2, color: theme.series[metric.color] }, itemStyle: { color: theme.series[metric.color] },
        ...(lineIndex === 0 ? markers : {}) })
    })
  })
  if (pulseIndex >= 0 && exams.some((exam) => exam.heartRateBpm !== null)) series.push({ type: 'scatter', name: t('metrics.ecgHeartRate'), xAxisIndex: pulseIndex, yAxisIndex: pulseIndex, symbol: 'diamond', symbolSize: 9, itemStyle: { color: theme.event },
    ...(metrics.pulse.length || metrics.restingPulse.length ? {} : markers),
    data: exams.filter((exam) => exam.heartRateBpm !== null && Number.isFinite(exam.heartRateBpm)).map((exam): Datum => ({
      value: [dayTime(exam.performedOn), exam.heartRateBpm], name: t('metrics.ecgHeartRate'), unit: '/min', day: exam.performedOn, reported: true,
    })) })
  if (eventIndex >= 0) series.push({ type: 'scatter', name: t('panels.ecg'), xAxisIndex: eventIndex, yAxisIndex: eventIndex, symbol: 'diamond', symbolSize: 12, itemStyle: { color: theme.event }, ...markers,
    data: [...groupEcg(exams)].map(([day, list]): Datum => ({ value: [dayTime(day), 1], day, name: t('panels.ecg'), ecgCount: list.length })) })
  if (journalIndex >= 0) {
    const color = theme.series[5] || theme.axis
    const ranges = journalRangeBands(events, period).map((range) => area(range, color, .28))
    series.push({ type: 'scatter', name: t('panels.journal'), xAxisIndex: journalIndex, yAxisIndex: journalIndex, symbol: 'circle', symbolSize: 8, itemStyle: { color }, markLine,
      markArea: { silent: true, label: { show: false }, data: [...ranges, ...selectedBands] },
      data: [...groupJournalDays(events, period)].sort(([a], [b]) => a.localeCompare(b)).map(([day, list]): Datum => ({
        value: [dayTime(day), 1], day, name: t('panels.journal'), journalCount: list.length, journalKinds: [...new Set(list.map((event) => event.kind))],
      })) })
  }
  return {
    animation: false,
    useUTC: true,
    grid: layout.tracks.map((track) => ({ ...track, left: 62, right: 24 })),
    title: panels.map((panel, index) => ({ text: `${t(`panels.${panel.key}`)}${panel.unit ? ` · ${panel.unit}` : ''}`, left: 8, top: layout.tracks[index].top - 25, textStyle: { fontSize: 12, fontWeight: 600, color: theme.axis } })),
    legend: { type: 'scroll', top: 0, right: 8, left: 8, textStyle: { color: theme.axis, fontSize: 11 } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: panels.map((_panel, index) => ({ type: 'time', gridIndex: index, min, max, boundaryGap: [0, 0],
      axisLabel: { ...axisLabel, show: index === panels.length - 1, formatter: (value: number) => formatDate(new Date(value).toISOString().slice(0, 10)) },
      axisTick: { show: index === panels.length - 1 }, axisLine: { lineStyle: { color: theme.grid } }, splitLine: { show: false } })),
    yAxis: panels.map((panel, index) => panel.key === 'ecg' || panel.key === 'journal' ? { type: 'value', gridIndex: index, min: 0, max: 2, show: false } : {
      type: 'value', gridIndex: index, scale: true, splitNumber: 3, axisLabel, splitLine: { lineStyle: { color: theme.grid } },
    }),
    tooltip: { trigger: 'axis', renderMode: 'richText', backgroundColor: theme.tooltipBg, textStyle: { color: theme.tooltipFg }, formatter: (params: unknown) => renderTooltip(params, t) },
    dataZoom: [{ type: 'slider', xAxisIndex: panels.map((_panel, index) => index), filterMode: 'none', bottom: 3, height: 22, showDetail: false, ...zoom }],
    series,
  }
}

export function TrendChart({ metrics, exams, period, chosen, onChoose, events, marked }: { metrics: DailyMetrics; exams: EcgTrend[]; period: DatePeriod; chosen: string; onChoose: (day: string) => void; events: JournalEvent[]; marked: DatePeriod | null }) {
  const { t } = useTranslation('trends')
  const theme = useChartTheme()
  const zoom = useRef<Zoom | undefined>(undefined)
  const choose = useRef(onChoose)
  choose.current = onChoose
  const option = useMemo(() => buildTrendChart(metrics, exams, period, chosen, theme, t, zoom.current, { events, range: marked }), [metrics, exams, period, chosen, theme, t, events, marked])
  const { height } = trackLayout(activeTracks(metrics, exams, events))
  return <EChart height={height} option={option} ariaLabel={t('chartLabel')} onEvents={{ click: (params: unknown) => {
    const day = (params as { data?: Datum }).data?.day
    if (day) choose.current(day)
  }, datazoom: (params: unknown) => {
    const event = params as { start?: number; end?: number; batch?: Zoom[] }
    const selected = event.batch?.[0] ?? event
    if (typeof selected.start === 'number' && typeof selected.end === 'number') zoom.current = { start: selected.start, end: selected.end }
  } }} />
}
