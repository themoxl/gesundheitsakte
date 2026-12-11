/** Shared analytics cards: only arithmetic of the selected, recorded period. */
import type { EChartsOption, LineSeriesOption } from 'echarts'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme } from '@/core/charts'
import { formatDate, formatNumber } from '@/core/format'
import { Panel } from '@/core/ui'
import { coverageStrip, dayIndex, describe, measuredDays, primaryPoints, withGaps } from './analytics'
import type { Series, VitalSlug } from './api'
import { DECIMALS, TYPE_UNIT } from './format'

export const VITAL_RANGES = [7, 30, 90, 365] as const
export type VitalRange = `${typeof VITAL_RANGES[number]}` | 'all'

export function isVitalRange(value: string | null): value is VitalRange {
  return value === 'all' || VITAL_RANGES.some((days) => String(days) === value)
}

function meanDigits(slug: VitalSlug): number {
  return Math.max(1, DECIMALS[slug])
}

export function displayAverage(series: Series | undefined, slug: VitalSlug): string | null {
  const mean = describe(primaryPoints(series))?.mean
  if (mean === undefined) return null
  if (slug === 'bp') {
    const dia = describe(series?.components.find((c) => c.key === 'diastolic')?.points ?? [])?.mean
    return `${formatNumber(mean, 1)}/${formatNumber(dia, 1)}`
  }
  return formatNumber(mean, meanDigits(slug))
}

/** Compact period preview. Keep the y-scale honest and use actual times, not equally spaced readings. */
export function VitalMiniChart({ series, slug, from, to }: { series: Series; slug: VitalSlug; from: string; to: string }) {
  const { t } = useTranslation('vitals')
  const theme = useChartTheme()
  const option = useMemo<EChartsOption>(() => {
    const components = slug === 'bp' ? series.components.filter((c) => c.key === 'systolic' || c.key === 'diastolic') : series.components.slice(0, 1)
    const lines: LineSeriesOption[] = components.map((c, i) => ({
      name: c.key,
      type: 'line',
      data: withGaps(c.points, series.bucket).map((p) => [p.t, p.v]),
      smooth: false, connectNulls: false, showSymbol: true, symbolSize: 4, symbol: slug === 'bp' && i === 1 ? 'diamond' : 'circle', silent: true,
      lineStyle: { width: 1.8, color: theme.series[i], type: slug === 'bp' && i === 1 ? 'dashed' : 'solid' }, itemStyle: { color: theme.series[i] },
    }))
    const nextDay = new Date(`${to}T00:00:00`)
    nextDay.setDate(nextDay.getDate() + 1)
    return {
      animation: false,
      grid: { top: 8, left: 3, right: 3, bottom: 8 },
      xAxis: { type: 'time', min: new Date(`${from}T00:00:00`).getTime(), max: nextDay.getTime() - 1, show: false },
      yAxis: { type: 'value', scale: true, show: false, splitLine: { show: false } },
      tooltip: { show: false },
      series: lines,
    }
  }, [series, slug, from, to, theme])
  if (primaryPoints(series).length === 0) return <p className="tiny muted vit-mini-empty">{t('overview.noPeriod')}</p>
  return <EChart className="vit-mini-chart" option={option} height={72} ariaLabel={t('overview.sparkline', { type: t(`types.${slug}`) })} />
}

export function VitalRangeSummary({ series, slug, from, to }: { series: Series; slug: VitalSlug; from: string | null; to: string }) {
  const { t } = useTranslation('vitals')
  const primary = primaryPoints(series)
  const stats = describe(primary)
  if (!stats) return null
  const days = measuredDays(primary)
  const strip = coverageStrip(primary, from, to)
  const totalDays = from ? dayIndex(to) - dayIndex(from) + 1 : null
  const components = series.components.flatMap((component) => {
    const summary = describe(component.points)
    return summary ? [{ component, summary }] : []
  })
  return (
    <Panel title={t('analytics.title')} className="vit-analytics-panel" actions={<span className="tiny muted">{from ? `${formatDate(from)} – ${formatDate(to)}` : t('chart.ranges.all')}</span>}>
      <div className="vit-analytics-summary">
        <div className="vit-analytics-intro">
          <div className="vit-analytics-kpi"><span>{t('analytics.confirmed')}</span><strong className="num">{formatNumber(stats.count)}</strong></div>
          <div className="vit-analytics-kpi">
            <span>{t('analytics.measuredDays')}</span>
            <strong className="num">{formatNumber(days.size)}{totalDays !== null && <small> / {formatNumber(totalDays)}</small>}</strong>
            {totalDays !== null && <small>{t('analytics.without', { count: Math.max(0, totalDays - days.size) })}</small>}
          </div>
          <div className="vit-coverage">
            <div className="vit-coverage-label"><span className="small muted">{t('analytics.coverage')}</span><span className="tiny muted">{formatDate(strip[0]?.date)} – {formatDate(to)}</span></div>
            <div className="vit-coverage-strip" role="img" aria-label={t('analytics.coverageAria', { recorded: strip.filter((d) => d.count > 0).length, total: strip.length })}>
              {strip.map(({ date, count }) => <span className="vit-day" data-measured={count > 0} title={`${formatDate(date)} · ${t('chart.count', { count })}`} key={date} />)}
            </div>
            <div className="vit-coverage-legend"><span><i data-measured="true" />{t('analytics.recorded')}</span><span><i data-measured="false" />{t('analytics.notRecorded')}</span></div>
          </div>
        </div>
        <div className="vit-analytics-components">
          {components.map(({ component, summary }) => {
            const type = component.key === 'pulse' ? 'pulse' : slug
            const unit = TYPE_UNIT[type]
            const label = slug === 'bp' ? t(`components.${component.key}`) : t(`types.${slug}`)
            const first = component.points[0]
            const last = component.points.at(-1)
            const delta = first && last && dayIndex(last.t) > dayIndex(first.t) ? last.v - first.v : null
            return (
              <article className="vit-component-stat" key={component.key}>
                <h4>{label} <small>{unit}</small></h4>
                <dl>
                  <div><dt>{t('analytics.average')}</dt><dd className="num">{formatNumber(summary.mean, meanDigits(type))}</dd></div>
                  <div><dt>{t('analytics.min')}</dt><dd className="num">{formatNumber(summary.min, DECIMALS[type])}</dd></div>
                  <div><dt>{t('analytics.max')}</dt><dd className="num">{formatNumber(summary.max, DECIMALS[type])}</dd></div>
                  {delta !== null && <div><dt>{t('analytics.delta')}</dt><dd className="num">{delta > 0 ? '+' : ''}{formatNumber(delta, meanDigits(type))}</dd></div>}
                </dl>
                {delta !== null && first && last && <p className="tiny muted">{t('analytics.deltaDays', { from: formatDate(first.t), to: formatDate(last.t) })}</p>}
                <p className="tiny muted">{t('analytics.componentCount', { count: summary.count, unit })}</p>
              </article>
            )
          })}
        </div>
        <p className="tiny muted vit-analytics-hint">{t('analytics.method')}</p>
      </div>
    </Panel>
  )
}
