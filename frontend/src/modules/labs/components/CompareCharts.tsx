import type { EChartsOption } from 'echarts'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme } from '@/core/charts'
import { formatDate, formatNumber } from '@/core/format'
import { formatLabNumber, formatValueWithUnit, referenceMessage, unitLabel } from '../units'
import { buildTrendOption, VALUE_SERIES_ID } from './trendOption'
import { comparablePoints, indexedSeries, type ComparisonPoint, type ComparisonSeries } from './compareModel'

const at = (date: string) => `${date}T12:00:00`
const html = (str: string) => str.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]!)

/** Use aligned dates across the individual plots, but never mix their units/scales. */
export function AlignedCompareChart({ item, start, end, selectedId, onPick }: {
  item: ComparisonSeries; start: string; end: string; selectedId?: string; onPick: (point: ComparisonPoint) => void
}) {
  const { t } = useTranslation('labs')
  const theme = useChartTheme()
  const points = useMemo(() => comparablePoints(item.points, item.unit), [item.points, item.unit])
  const option = useMemo(() => {
    const option = buildTrendOption(points.map((point) => ({ ...point, id: point.observationId })), theme, {
      name: item.row.name, unitLabel: unitLabel(item.unit), selectedId,
      formatValue: (value) => formatLabNumber(value, item.decimals), formatDate,
      labels: { position: (status) => t(referenceMessage[status]), reference: t('details.reference') },
    })
    if (start && end && start < end && option.xAxis && !Array.isArray(option.xAxis)) {
      option.xAxis = { ...option.xAxis, min: at(start), max: at(end) }
    }
    return option
  }, [points, item.row.name, item.unit, item.decimals, theme, selectedId, start, end, t])
  const latest = useRef({ points, onPick })
  latest.current = { points, onPick }
  const events = useMemo(() => ({ click: (raw: unknown) => {
    const event = raw as { seriesId?: string; dataIndex?: number }
    if (event.seriesId !== VALUE_SERIES_ID || event.dataIndex === undefined) return
    const point = latest.current.points[event.dataIndex]
    if (point) latest.current.onPick(point)
  } }), [])
  return <EChart option={option} height={234} ariaLabel={t('trend.chartLabel', { name: item.row.name })} onEvents={events} />
}

/** Optional combined index plot; different units are not placed on the same numeric axis. */
export function IndexCompareChart({ items, start, end, selectedId, onPick }: {
  items: ComparisonSeries[]; start: string; end: string; selectedId?: string; onPick: (item: ComparisonSeries, point: ComparisonPoint) => void
}) {
  const { t } = useTranslation('labs')
  const theme = useChartTheme()
  const lines = useMemo(() => indexedSeries(items), [items])
  const option = useMemo<EChartsOption>(() => ({
    textStyle: { fontFamily: theme.font, color: theme.axis },
    color: theme.series,
    animationDuration: 200,
    grid: { top: 50, bottom: 76, left: 60, right: 24 },
    legend: { type: 'scroll', textStyle: { color: theme.axis }, top: 0 },
    xAxis: { type: 'time', axisLabel: { color: theme.axis }, axisLine: { lineStyle: { color: theme.axis } },
      ...(start && end && start < end ? { min: at(start), max: at(end) } : {}) },
    yAxis: { type: 'value', name: t('compare.indexAxis'), scale: true, nameTextStyle: { color: theme.axis },
      axisLabel: { color: theme.axis }, splitLine: { lineStyle: { color: theme.grid } } },
    dataZoom: [{ type: 'slider', filterMode: 'none', bottom: 10, height: 20, textStyle: { color: theme.axis }, borderColor: theme.grid }, { type: 'inside', filterMode: 'none' }],
    tooltip: { trigger: 'item', backgroundColor: theme.tooltipBg, borderColor: theme.grid, textStyle: { color: theme.tooltipFg },
      formatter: (raw: unknown) => {
        const event = raw as { seriesIndex?: number; data?: { observationId?: string } }
        const line = lines[event.seriesIndex ?? -1]
        const datum = line?.indexed.find(({ point }) => point.observationId === event.data?.observationId)
        if (!datum) return ''
        return [html(line.row.name), `<strong>${html(formatValueWithUnit(datum.point, line.decimals))}</strong>`,
          `${html(t('compare.indexAxis'))}: ${html(formatNumber(datum.value, 1))}`, html(formatDate(datum.point.date)),
          `${html(t('compare.first'))}: ${html(formatDate(line.baseline.date))}`].join('<br/>')
      } },
    series: lines.map((line, index) => ({
      id: line.row.key, type: 'line', name: line.row.name, showSymbol: true, smooth: false, symbol: 'circle',
      lineStyle: { width: 2, color: theme.series[index] }, itemStyle: { color: theme.series[index] },
      data: line.indexed.map(({ point, value }) => ({ value: [at(point.date), value], observationId: point.observationId, symbolSize: point.observationId === selectedId ? 12 : 7 })),
      ...(index === 0 ? { markLine: { silent: true, symbol: 'none', lineStyle: { color: theme.axis, type: 'dashed' }, label: { show: false }, data: [{ yAxis: 100 }] } } : {}),
    })),
  }), [lines, start, end, theme, selectedId, t])
  const latest = useRef({ lines, onPick })
  latest.current = { lines, onPick }
  const events = useMemo(() => ({ click: (raw: unknown) => {
    const event = raw as { seriesIndex?: number; data?: { observationId?: string } }
    const line = latest.current.lines[event.seriesIndex ?? -1]
    const point = line?.indexed.find(({ point }) => point.observationId === event.data?.observationId)?.point
    if (point) latest.current.onPick(line, point)
  } }), [])
  return <section className="lab-compare-card lab-compare-index" aria-label={t('compare.indexTitle')}>
    <h3>{t('compare.indexTitle')}</h3>
    <p className="small muted">{t('compare.indexHint')}</p>
    {lines.length < 2 ? <p className="small muted">{t('compare.indexEmpty')}</p> : <>
      <EChart option={option} height={330} ariaLabel={t('compare.indexTitle')} onEvents={events} />
      <div className="lab-compare-baselines">{lines.map((line) => <span key={line.row.key} className="small muted">{line.row.name}: {formatDate(line.baseline.date)}</span>)}</div>
      {lines.length !== items.length && <p className="small muted">{t('compare.indexExcluded', { count: items.length - lines.length })}</p>}
    </>}
  </section>
}
