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
import { withGaps } from './analytics'
import { DECIMALS, TYPE_UNIT } from './format'
import { chartPlainText, clipEventRange, journalWindow, MAX_OVERLAY_EVENTS, visibleJournalEvents, type EventRange, type JournalEvent } from './journal'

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
  rangeFrom?: string | null
  rangeTo?: string | null
  journalEvents?: JournalEvent[]
  journalDraft?: EventRange | null
  onEventOpen?: (eventId: string) => void
  /** While annotating, raw own-person points select exact times instead of details. */
  onTimeSelect?: (at: string) => void
}

interface PointDatum {
  value: [string, number | null]
  id: string | null
  min: number | null
  max: number | null
  n: number
  own: boolean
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
  opts: { axisIndex?: number; selectedId?: string | null; bucket: Bucket; own?: boolean; pattern?: 'solid' | 'dashed' | 'dotted'; symbol?: 'circle' | 'diamond' | 'rect' },
): LineSeriesOption {
  const data: PointDatum[] = withGaps(points, opts.bucket).map((p) => ({
    value: [p.t, p.v],
    id: p.id,
    min: p.min,
    max: p.max,
    n: p.n,
    own: opts.own ?? true,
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
    symbol: opts.symbol ?? 'circle',
    symbolSize: opts.bucket === 'raw' ? points.length > 200 ? 3 : 5 : 6,
    lineStyle: { width: 2, color, type: opts.pattern ?? 'solid' },
    itemStyle: { color },
    emphasis: { focus: 'series' },
    connectNulls: false,
    z: 3,
  }
}

/** Observed minimum and maximum of each bucket, as independent vertical ranges (not interpolated bands). */
function rangesFor(line: LineSeriesOption): LineSeriesOption | null {
  const points = line.data as unknown as PointDatum[]
  const data: Array<[string, number | null]> = []
  for (const point of points) {
    if (point.min === null || point.max === null || point.min === point.max) continue
    const time = point.value[0]
    data.push([time, point.min], [time, point.max], [time, null])
  }
  if (!data.length) return null
  return {
    type: 'line', name: line.name, xAxisIndex: line.xAxisIndex, yAxisIndex: line.yAxisIndex,
    data, smooth: false, connectNulls: false, showSymbol: false, silent: true,
    tooltip: { show: false }, lineStyle: { color: line.lineStyle?.color, opacity: 0.42, width: 3 },
    emphasis: { disabled: true }, z: 1,
  }
}

const JOURNAL_MARK_PREFIX = 'journal-event:'

/** Use real recorded x coordinates (UTC instants), never fabricate a y value. The low layer
 * does not hide measurement symbols and is independent of the metric legend. */
function journalMarkSeries(events: JournalEvent[], draft: EventRange | null | undefined, axisIndex: number, from: number | undefined, to: number | undefined, theme: ChartTheme, t: TFunction): LineSeriesOption[] {
  const areas: NonNullable<NonNullable<LineSeriesOption['markArea']>['data']> = []
  const lines: NonNullable<NonNullable<LineSeriesOption['markLine']>['data']> = []
  const byMarker = new Map(events.map((event) => [`${JOURNAL_MARK_PREFIX}${event.id}`, event]))
  const tooltip = {
    trigger: 'item' as const,
    formatter: (params: unknown) => {
      const event = byMarker.get((params as { name?: string })?.name ?? '')
      if (!event) return ''
      const title = chartPlainText(event.title)
      const kind = t(`journal:kinds.${event.kind}`, { defaultValue: t('journal:kinds.other') })
      const time = event.endAt && Date.parse(event.endAt) > Date.parse(event.startAt)
        ? `${formatDateTime(event.startAt)} – ${formatDateTime(event.endAt)}`
        : formatDateTime(event.startAt)
      return [title, kind, time].join('\n')
    },
  }
  for (const event of events) {
    const clipped = clipEventRange(event, from, to)
    if (!clipped) continue
    const name = `${JOURNAL_MARK_PREFIX}${event.id}`
    if (clipped.end !== null) {
      areas.push([{ name, xAxis: clipped.start }, { xAxis: clipped.end }])
    } else {
      lines.push({ name, xAxis: clipped.start })
    }
  }
  const result: LineSeriesOption[] = []
  const emptyLayer: LineSeriesOption = {
    type: 'line', data: [], showSymbol: false, xAxisIndex: axisIndex, yAxisIndex: axisIndex,
    lineStyle: { opacity: 0 }, emphasis: { disabled: true }, z: 0,
  }
  if (areas.length || lines.length) {
    result.push({
      ...emptyLayer, name: t('vitals:journal.legend'), itemStyle: { color: theme.event },
      markArea: { silent: false, itemStyle: { color: theme.event, opacity: 0.14 }, label: { show: false }, tooltip, data: areas },
      markLine: { silent: false, symbol: 'none', lineStyle: { color: theme.event, width: 2, type: 'dashed' }, label: { show: false }, tooltip, data: lines },
    })
  }
  const selected = draft ? clipEventRange(draft, from, to) : null
  if (selected) {
    result.push({
      ...emptyLayer, name: t('vitals:journal.draftLegend'), silent: true, itemStyle: { color: theme.axis },
      markArea: { silent: true, itemStyle: { color: theme.axis, opacity: 0.12, borderColor: theme.axis, borderWidth: 1 }, label: { show: false }, data: selected.end === null ? [] : [[{ xAxis: selected.start }, { xAxis: selected.end }]] },
      markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.axis, width: 2 }, label: { show: false }, data: selected.end === null ? [{ xAxis: selected.start }] : [{ xAxis: selected.start }, { xAxis: selected.end }] },
    })
  }
  return result
}

interface ChartZoom { start: number; end: number }

/** Raw own-person points are the only measurement timestamps that can be used as annotation times. */
export function handleVitalChartClick(current: VitalsChartProps, params: unknown) {
  const click = params as { componentType?: string; name?: string; data?: PointDatum }
  const marker = click.name
  if ((click.componentType === 'markArea' || click.componentType === 'markLine') && marker?.startsWith(JOURNAL_MARK_PREFIX)) {
    const eventId = marker.slice(JOURNAL_MARK_PREFIX.length)
    if (current.journalEvents?.some((event) => event.id === eventId && event.personId === current.main.series.personId)) current.onEventOpen?.(eventId)
    return
  }
  const datum = click.data
  if (current.bucket !== 'raw' || !datum?.own || !datum.id || !datum.value || datum.n <= 0) return
  if (current.onTimeSelect) current.onTimeSelect(datum.value[0])
  else current.onSelect?.(datum.id)
}

export function buildChartOption(props: VitalsChartProps, theme: ChartTheme, t: TFunction, zoom?: ChartZoom): EChartsOption {
  const { type, bucket, main, compare = [], selectedId, rangeFrom, rangeTo } = props
  const raw = bucket === 'raw'
  const decimals = DECIMALS[type]
  const unit = TYPE_UNIT[type]
  const series: LineSeriesOption[] = []
  const eventWindow = journalWindow(rangeFrom ?? null, rangeTo ?? null)
  const events = visibleJournalEvents(props.journalEvents ?? [], main.series.personId, eventWindow).slice(0, MAX_OVERLAY_EVENTS)
  const byKey = Object.fromEntries(main.series.components.map((c) => [c.key, c.points]))
  // blood pressure: the pulse gets its own panel below (same time axis) instead of a second y-axis
  const pulsePanel = type === 'bp' && (byKey.pulse ?? []).length > 0
  if (type === 'bp') {
    series.push(lineSeries(t('vitals:components.systolic'), byKey.systolic ?? [], theme.series[0], theme, { selectedId, bucket }))
    series.push(lineSeries(t('vitals:components.diastolic'), byKey.diastolic ?? [], theme.series[1], theme, { selectedId, bucket, pattern: 'dashed', symbol: 'diamond' }))
    if (pulsePanel) {
      series.push(lineSeries(t('vitals:components.pulse'), byKey.pulse ?? [], theme.series[2], theme, { axisIndex: 1, selectedId, bucket, pattern: 'dotted', symbol: 'rect' }))
    }
  } else {
    const mainColor = resolveColor(compare.length ? main.color : null, theme, theme.series[0])
    series.push(lineSeries(main.label, main.series.components[0]?.points ?? [], mainColor, theme, { selectedId, bucket }))
    compare.forEach((item, index) => {
      const color = resolveColor(item.color, theme, theme.series[(index + 1) % theme.series.length])
      series.push(lineSeries(item.label, item.series.components[0]?.points ?? [], color, theme, { bucket, own: false, pattern: index % 2 ? 'dotted' : 'dashed', symbol: index % 2 ? 'rect' : 'diamond' }))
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
      axisLabel: { ...axisLabel, formatter: (v: number) => formatNumber(v) },
      minInterval: 10 ** -Math.max(decimals, raw ? 0 : 1),
      splitLine: { show: true, lineStyle: { color: theme.grid } },
    },
  ]
  const times = series.flatMap((s) => (s.data as unknown as PointDatum[]).map((d) => new Date(d.value[0]).getTime()))
  // An all-history curve may start at an earlier journal event, but a fixed visible
  // range never expands to an out-of-period interval endpoint.
  for (const event of events) {
    const visible = clipEventRange(event, eventWindow.start ? Date.parse(eventWindow.start) : undefined, eventWindow.end ? Date.parse(eventWindow.end) - 1 : undefined)
    if (visible) times.push(visible.start, visible.end ?? visible.start)
  }
  if (rangeFrom) times.push(new Date(`${rangeFrom}T00:00:00`).getTime())
  if (rangeTo) {
    const end = new Date(`${rangeTo}T00:00:00`)
    end.setDate(end.getDate() + 1)
    times.push(end.getTime() - 1)
  }
  let startTime = times.length ? Math.min(...times) : undefined
  let endTime = times.length ? Math.max(...times) : undefined
  if (startTime !== undefined && endTime === startTime) {
    startTime -= 12 * 60 * 60_000
    endTime += 12 * 60 * 60_000
  }
  const timeAxis = (gridIndex: number, labels: boolean) => ({
    type: 'time' as const,
    gridIndex,
    min: startTime,
    max: endTime,
    axisLabel: { ...axisLabel, show: labels, hideOverlap: true },
    axisLine: { lineStyle: { color: theme.axis } },
    axisTick: { show: labels },
    splitLine: { show: false },
  })
  const xAxis: EChartsOption['xAxis'] = [timeAxis(0, !pulsePanel)]
  let grid: EChartsOption['grid'] = { left: 56, right: 20, top: 44, bottom: 68 }
  if (pulsePanel) {
    yAxis.push({
      type: 'value',
      gridIndex: 1,
      name: `${t('vitals:components.pulse')} (/min)`,
      nameTextStyle: { color: theme.axis },
      scale: true,
      splitNumber: 2,
      axisLabel: { ...axisLabel, formatter: (v: number) => formatNumber(v) },
      minInterval: raw ? 1 : 0.1,
      splitLine: { show: true, lineStyle: { color: theme.grid } },
    })
    xAxis.push(timeAxis(1, true))
    grid = [
      { left: 56, right: 20, top: 44, height: '43%' },
      { left: 56, right: 20, top: '64%', bottom: 68 },
    ]
  }
  const markerFrom = eventWindow.start ? Math.max(Date.parse(eventWindow.start), startTime ?? -Infinity) : startTime
  const markerTo = eventWindow.end ? Math.min(Date.parse(eventWindow.end) - 1, endTime ?? Infinity) : endTime
  const markers = journalMarkSeries(events, props.journalDraft, 0, markerFrom, markerTo, theme, t)
  if (pulsePanel) markers.push(...journalMarkSeries(events, props.journalDraft, 1, markerFrom, markerTo, theme, t))
  return {
    animation: false,
    textStyle: { fontFamily: theme.font },
    grid,
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: { type: 'scroll', top: 0, data: [...new Set([...series, ...markers].map((line) => String(line.name)))], textStyle: { color: theme.axis } },
    tooltip: {
      trigger: 'axis',
      renderMode: 'richText',
      backgroundColor: theme.tooltipBg,
      borderColor: theme.grid,
      textStyle: { color: theme.tooltipFg },
      formatter: (params: unknown) => {
        const list = ((Array.isArray(params) ? params : [params]) as Array<{ seriesName: string; marker: string; data: PointDatum; seriesIndex: number }>).filter((p) => p.data?.value && typeof p.data.value[1] === 'number' && p.data.n > 0)
        if (!list.length) return ''
        const first = list[0].data
        const when = raw ? formatDateTime(first.value[0]) : formatDate(first.value[0])
        const lines = list.map((p) => {
          const d = p.data
          const unitText = type === 'bp' && p.seriesName === t('vitals:components.pulse') ? '/min' : unit
          const digits = type === 'bp' && p.seriesName === t('vitals:components.pulse') ? 0 : decimals
          let text = `${p.seriesName}: ${number(d.value[1]!, raw ? digits : Math.max(digits, 1))} ${unitText}`
          if (!raw && d.min !== null && d.max !== null) {
            text += ` (${number(d.min, digits)}–${number(d.max, digits)}, ${t('vitals:chart.count', { count: d.n })})`
          }
          return text
        })
        const header = raw ? when : `${t(`vitals:chart.bucketLabel.${bucket}`)} ${when}`
        return [header, ...lines].join('\n')
      },
    },
    xAxis,
    yAxis,
    dataZoom: [
      { type: 'inside', xAxisIndex: pulsePanel ? [0, 1] : [0], filterMode: 'none', ...zoom },
      { type: 'slider', xAxisIndex: pulsePanel ? [0, 1] : [0], filterMode: 'none', bottom: 2, height: 23,
        showDataShadow: false, borderColor: theme.grid, backgroundColor: theme.tooltipBg, fillerColor: theme.band,
        handleStyle: { color: theme.series[0], borderColor: theme.axis }, textStyle: { color: theme.axis }, ...zoom },
    ],
    series: raw ? [...series, ...markers] : [...series, ...series.map(rangesFor).filter((line): line is LineSeriesOption => line !== null), ...markers],
  }
}

export function VitalsChart(props: VitalsChartProps) {
  const { t } = useTranslation('vitals')
  const theme = useChartTheme()
  // Preserve the currently zoomed-in window across point selection and annotations.
  // A new person/type/aggregation/date range gets a fresh window.
  const identity = JSON.stringify([props.main.series.personId, props.type, props.bucket, props.rangeFrom, props.rangeTo, props.compare?.map((s) => s.series.personId)])
  const view = useRef<{ identity: string; zoom?: ChartZoom }>({ identity })
  if (view.current.identity !== identity) view.current = { identity }
  const option = useMemo(() => buildChartOption(props, theme, t, view.current.zoom), [props, theme, t])
  // EChart binds handlers once at init: keep the callback in a ref so it never goes stale
  const actions = useRef(props)
  actions.current = props
  const onEvents = useMemo(
    () => ({
      click: (params: unknown) => {
        handleVitalChartClick(actions.current, params)
      },
      datazoom: (params: unknown) => {
        const payload = params as { start?: number; end?: number; batch?: Array<{ start?: number; end?: number }> }
        const zoom = payload.batch?.[0] ?? payload
        if (typeof zoom.start === 'number' && typeof zoom.end === 'number') view.current.zoom = { start: zoom.start, end: zoom.end }
      },
    }),
    [],
  )
  const empty = props.main.series.components.every((c) => c.points.length === 0) && !(props.compare ?? []).some((c) => c.series.components.some((x) => x.points.length))
  if (empty) return <p className="muted small vit-chart-empty">{t('chart.empty')}</p>
  return (
    <EChart
      option={option}
      height={props.height ?? (props.type === 'bp' ? 420 : 350)}
      className="vit-chart"
      ariaLabel={t('chart.aria', { type: t(`types.${props.type}`) })}
      onEvents={onEvents}
    />
  )
}
