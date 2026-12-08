/**
 * ECharts wrapper (docs/design.md §6). Loads echarts lazily, waits for a visible size (ResizeObserver),
 * applies options with `notMerge: true`, switches animation off under prefers-reduced-motion and disposes on
 * unmount. Build options from `useChartTheme()` so colours follow the design:
 *
 *   const theme = useChartTheme()
 *   <EChart option={{ color: theme.series, xAxis: { type: 'time' }, ... }} height={320} ariaLabel="HbA1c-Verlauf" />
 */
import type { ECharts, EChartsOption } from 'echarts'
import { useEffect, useRef } from 'react'
import { prefersReducedMotion } from './chartTheme'

type Handler = (params: unknown) => void

export interface EChartProps {
  option: EChartsOption
  height?: number | string
  className?: string
  ariaLabel: string
  /** ECharts events, e.g. `{ click: (p) => openSource(p) }` */
  onEvents?: Record<string, Handler>
  onReady?: (chart: ECharts) => void
}

export function EChart({ option, height = 320, className, ariaLabel, onEvents, onReady }: EChartProps) {
  const ref = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  const latest = useRef({ option, onEvents, onReady })
  latest.current = { option, onEvents, onReady }

  const apply = () => {
    const instance = chart.current
    if (!instance) return
    const opt = prefersReducedMotion() ? { ...latest.current.option, animation: false } : latest.current.option
    instance.setOption(opt, { notMerge: true })
  }

  useEffect(() => {
    const element = ref.current
    if (!element) return
    let disposed = false
    let observer: ResizeObserver | null = null

    const init = async () => {
      const echarts = await import('echarts')
      if (disposed || chart.current || !element.clientWidth || !element.clientHeight) return
      const instance = echarts.init(element, undefined, { renderer: 'canvas' })
      chart.current = instance
      for (const [name, handler] of Object.entries(latest.current.onEvents ?? {})) instance.on(name, handler)
      apply()
      latest.current.onReady?.(instance)
    }

    observer = new ResizeObserver(() => {
      if (chart.current) chart.current.resize()
      else void init()
    })
    observer.observe(element)
    void init()

    return () => {
      disposed = true
      observer?.disconnect()
      chart.current?.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    apply()
  }, [option])

  return <div ref={ref} className={className} role="img" aria-label={ariaLabel} style={{ width: '100%', height }} />
}
