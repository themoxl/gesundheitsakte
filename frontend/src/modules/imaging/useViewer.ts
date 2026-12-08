/**
 * Viewer state for one series (DICOM-Viewer app.js): stack position, tool, window, zoom/pan and abortable
 * frame loading (AbortController + generation; loading text only after 180 ms). Color series load PNG frames and
 * have no windowing: no presets, and the window tool falls back to stacking while one is shown.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchFrame, imagingError, type Frame, type Series } from './api'
import { autoWindow, clampZoom, fullRange, windowPresets, type WindowPresetOption, type WindowState } from './windowing'

export type Tool = 'stack' | 'pan' | 'zoom' | 'window' | 'point'

const NO_PRESETS: WindowPresetOption[] = []

export interface FrameState {
  frame: Frame | null
  loading: boolean
  error: string | null
}

export function useFrame(seriesId: string | null, index: number, color = false): FrameState {
  const { t } = useTranslation('imaging')
  const [state, setState] = useState<FrameState>({ frame: null, loading: false, error: null })
  const generation = useRef(0)

  useEffect(() => {
    if (!seriesId) return
    const current = ++generation.current
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      if (current === generation.current) setState((s) => ({ ...s, loading: true }))
    }, 180)
    fetchFrame(seriesId, index, controller.signal, color)
      .then((frame) => {
        if (current === generation.current) setState({ frame, loading: false, error: null })
      })
      .catch((error: unknown) => {
        if (current === generation.current && !controller.signal.aborted) {
          setState({ frame: null, loading: false, error: imagingError(error, t) })
        }
      })
      .finally(() => window.clearTimeout(timer))
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [seriesId, index, color, t])

  // a frame of another series (or of the other kind) must never be shown
  if (state.frame && (state.frame.seriesId !== seriesId || state.frame.color !== color)) {
    return { frame: null, loading: state.loading, error: state.error }
  }
  return state
}

export interface ViewerApi {
  index: number
  count: number
  goTo: (index: number) => void
  /** set the stack position of any series (e.g. before switching to it); clamped when shown */
  jumpTo: (seriesId: string, index: number) => void
  step: (delta: number) => void
  tool: Tool
  setTool: (tool: Tool) => void
  /** true-color series: no window, no presets (the window tool is not available) */
  color: boolean
  window: WindowState
  presetId: string
  presets: WindowPresetOption[]
  applyPreset: (id: string) => void
  setManualWindow: (window: WindowState) => void
  zoom: number
  setZoom: (zoom: number) => void
  pan: { x: number; y: number }
  setPan: (pan: { x: number; y: number }) => void
  reset: () => void
  frameState: FrameState
}

export function useViewer(series: Series | null, initialIndex?: number | null): ViewerApi {
  const count = series?.frameCount ?? 0
  const seriesId = series?.id ?? null
  const color = series?.color ?? false
  const [positions, setPositions] = useState<Record<string, number>>({})
  const [tool, setTool] = useState<Tool>('stack')
  const [manual, setManual] = useState<WindowState | null>(null)
  const [presetId, setPresetId] = useState('default')
  const [zoom, setZoomState] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const last = Math.max(count - 1, 0)
  const start =
    initialIndex !== null && initialIndex !== undefined && initialIndex >= 0 && initialIndex < count ? initialIndex : Math.floor(count / 2)
  const index = Math.min(seriesId ? (positions[seriesId] ?? start) : 0, last)
  const frameState = useFrame(seriesId, index, color)
  const frame = frameState.frame

  // another series: default window, fit to screen (the stack position is remembered per series)
  useEffect(() => {
    setManual(null)
    setPresetId('default')
    setZoomState(1)
    setPan({ x: 0, y: 0 })
  }, [seriesId])

  const goTo = useCallback(
    (next: number) => {
      if (!seriesId) return
      setPositions((p) => ({ ...p, [seriesId]: Math.max(0, Math.min(last, Math.round(next))) }))
    },
    [seriesId, last],
  )
  const jumpTo = useCallback((target: string, next: number) => {
    setPositions((p) => ({ ...p, [target]: Math.max(0, Math.round(next)) }))
  }, [])
  const step = useCallback(
    (delta: number) => {
      if (!seriesId) return
      setPositions((p) => ({ ...p, [seriesId]: Math.max(0, Math.min(last, (p[seriesId] ?? start) + delta)) }))
    },
    [seriesId, last, start],
  )
  const setZoom = useCallback((value: number) => setZoomState(clampZoom(value)), [])
  const presets = color ? NO_PRESETS : windowPresets(series)

  const applyPreset = useCallback(
    (id: string) => {
      const preset = presets.find((p) => p.id === id)
      if (!preset) return
      setPresetId(id)
      if (preset.kind === 'default') setManual(null)
      else if (preset.kind === 'auto') setManual(frame ? autoWindow(frame.pixels) : null)
      else if (preset.kind === 'full') setManual(frame ? fullRange(frame.pixels) : null)
      else if (preset.center !== undefined && preset.width !== undefined) setManual({ center: preset.center, width: preset.width })
    },
    [presets, frame],
  )

  const setManualWindow = useCallback(
    (value: WindowState) => {
      if (color) return
      setManual(value)
      setPresetId('custom')
    },
    [color],
  )

  const reset = useCallback(() => {
    setManual(null)
    setPresetId('default')
    setZoomState(1)
    setPan({ x: 0, y: 0 })
  }, [])

  const windowState: WindowState = manual ?? (frame ? { center: frame.defaultCenter, width: frame.defaultWidth } : { center: 0, width: 1 })

  return {
    index,
    count,
    goTo,
    jumpTo,
    step,
    tool: color && tool === 'window' ? 'stack' : tool, // the choice comes back with the next grayscale series
    setTool,
    color,
    window: windowState,
    presetId,
    presets,
    applyPreset,
    setManualWindow,
    zoom,
    setZoom,
    pan,
    setPan,
    reset,
    frameState,
  }
}
