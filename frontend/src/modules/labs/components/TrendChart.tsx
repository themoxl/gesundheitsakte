/** Trend chart (EChart + chart tokens). Click on a point -> `onSelect(pointId)`. */
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme } from '@/core/charts'
import { formatDate } from '@/core/format'
import { formatLabNumber, referenceMessage } from '../units'
import { buildTrendOption, VALUE_SERIES_ID, type TrendPoint } from './trendOption'

export interface TrendChartProps {
  points: TrendPoint[]
  name: string
  unitLabel: string
  decimals?: number | null
  selectedId?: string | null
  minDate?: string | null
  onSelect?: (id: string) => void
  height?: number
}

export function TrendChart({ points, name, unitLabel, decimals, selectedId, minDate, onSelect, height = 320 }: TrendChartProps) {
  const { t } = useTranslation('labs')
  const theme = useChartTheme()
  const visible = useMemo(() => points.filter((p) => p.valueNum !== null && (!minDate || p.date >= minDate)), [points, minDate])
  const option = useMemo(
    () =>
      buildTrendOption(points, theme, {
        name,
        unitLabel,
        selectedId,
        minDate,
        formatValue: (v) => formatLabNumber(v, decimals),
        formatDate: (d) => formatDate(d),
        labels: {
          position: (status) => t(referenceMessage[status]),
          reference: t('details.reference'),
        },
      }),
    [points, theme, name, unitLabel, selectedId, minDate, decimals, t],
  )
  // EChart binds handlers once at init -> read the latest points/callback through a ref
  const latest = useRef({ visible, onSelect })
  latest.current = { visible, onSelect }
  const onEvents = useMemo(
    () => ({
      click: (raw: unknown) => {
        const params = raw as { seriesId?: string; dataIndex?: number }
        if (params.seriesId !== VALUE_SERIES_ID || params.dataIndex === undefined) return
        const point = latest.current.visible[params.dataIndex]
        if (point) latest.current.onSelect?.(point.id)
      },
    }),
    [],
  )
  return <EChart option={option} height={height} ariaLabel={t('trend.chartLabel', { name })} onEvents={onEvents} className="lab-chart" />
}
