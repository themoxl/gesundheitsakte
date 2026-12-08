import { useEffect, useState } from 'react'
import { DESIGN_EVENT } from '@/core/design'
import { chartTheme, type ChartTheme } from './chartTheme'

/** Current chart theme; updates when the design changes (window event `design-gewechselt`). */
export function useChartTheme(): ChartTheme {
  const [theme, setTheme] = useState<ChartTheme>(chartTheme)
  useEffect(() => {
    const onChange = () => setTheme(chartTheme())
    window.addEventListener(DESIGN_EVENT, onChange)
    return () => window.removeEventListener(DESIGN_EVENT, onChange)
  }, [])
  return theme
}
