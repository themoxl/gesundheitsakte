import { useEffect, useState } from 'react'
import { useLayout } from '@/core/layout/LayoutProvider'

/** Match the shell's frame breakpoints, including the space occupied by a docked Thea panel. */
export function useLabContextPanel() {
  const { leftSlot, right, rightBody, setDrawer, setRight } = useLayout()
  const [mode, setMode] = useState<'docked' | 'overlay' | 'drawer' | null>(null)
  useEffect(() => {
    const workspace = leftSlot?.closest('.workspace')
    if (!workspace) return
    function updateMode(width: number) {
      setMode(width <= 720 ? 'drawer' : width <= 1050 ? 'overlay' : 'docked')
    }
    updateMode(workspace.clientWidth || window.innerWidth)
    const observer = new ResizeObserver(([entry]) => updateMode(entry.contentRect.width))
    observer.observe(workspace)
    return () => observer.disconnect()
  }, [leftSlot])

  return {
    ready: mode !== null,
    docked: mode === 'docked',
    matrixWidthReady: mode !== null && (mode !== 'docked' || right === 'hidden' || rightBody !== null),
    open() {
      if (mode === 'drawer') setDrawer('right')
      else setRight('open')
    },
  }
}
