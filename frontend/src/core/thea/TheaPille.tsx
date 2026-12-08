/**
 * Collapsed Thea (thea.md §8 TheaPille): bottom right, ghost 46 px, "Thea", state, counter of statements.
 * Draggable (position saved per device), Shift + double click resets. Thea off: "Thea · Aus – Zum Einschalten
 * klicken" - a click switches Thea on again.
 */
import { useRef, useState, type CSSProperties, type MouseEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { TheaGhost } from './TheaGhost'
import { useThea } from './TheaRoot'
import type { TheaUiState } from './types'
import { clampPill } from './windowGeometry'

const DRAG_THRESHOLD = 4

export function TheaPille({ state, count, off = false }: { state: TheaUiState; count: number; off?: boolean }) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const ref = useRef<HTMLButtonElement>(null)
  const drag = useRef<{ dx: number; dy: number; x0: number; y0: number; moved: boolean } | null>(null)
  const dragged = useRef(false)
  const [live, setLive] = useState<{ x: number; y: number } | null>(null)
  const saved = clampPill(thea.prefs.pillPosition, thea.viewport, { width: 180, height: 60 })
  const position = live ?? saved

  const onPointerDown = (event: PointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0) return
    const rect = ref.current?.getBoundingClientRect()
    drag.current = { dx: event.clientX - (rect?.left ?? 0), dy: event.clientY - (rect?.top ?? 0), x0: event.clientX, y0: event.clientY, moved: false }
    dragged.current = false
    ref.current?.setPointerCapture?.(event.pointerId)
  }
  const onPointerMove = (event: PointerEvent<HTMLButtonElement>) => {
    const current = drag.current
    if (!current) return
    if (!current.moved && Math.hypot(event.clientX - current.x0, event.clientY - current.y0) < DRAG_THRESHOLD) return
    current.moved = true
    const rect = ref.current?.getBoundingClientRect()
    setLive(
      clampPill({ x: event.clientX - current.dx, y: event.clientY - current.dy }, thea.viewport, {
        width: rect?.width ?? 180,
        height: rect?.height ?? 60,
      }),
    )
  }
  const onPointerUp = (event: PointerEvent<HTMLButtonElement>) => {
    const current = drag.current
    drag.current = null
    ref.current?.releasePointerCapture?.(event.pointerId)
    if (current?.moved && live) {
      dragged.current = true
      thea.updatePrefs({ pillPosition: live })
    }
    setLive(null)
  }
  const style = position ? ({ '--thea-pill-x': `${position.x}px`, '--thea-pill-y': `${position.y}px` } as CSSProperties) : undefined

  const common = {
    ref,
    type: 'button' as const,
    className: 'thea-pill',
    'data-thea': '',
    'data-positioned': position ? '' : undefined,
    style,
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onDoubleClick: (event: MouseEvent) => {
      if (event.shiftKey) thea.updatePrefs({ pillPosition: null })
    },
  }

  if (off) {
    return (
      <button
        {...common}
        data-off=""
        onClick={() => {
          if (dragged.current) return
          void thea.saveSettings({ enabled: true }).then(() => thea.setOpen(true))
        }}
        title={t('pill.offTitle')}
      >
        <TheaGhost size={30} state="ready" motion={false} concept={thea.prefs.concept} palette={thea.prefs.palette} />
        <span className="thea-pill-name">{t('pill.off')}</span>
      </button>
    )
  }
  return (
    <button
      {...common}
      onClick={() => {
        if (dragged.current) {
          dragged.current = false
          return
        }
        thea.setOpen(true)
      }}
      aria-label={t('open')}
      title={`${t('open')} (Alt+T)`}
    >
      <TheaGhost size={46} state={state} motion={thea.prefs.motion} concept={thea.prefs.concept} palette={thea.prefs.palette} />
      <span className="thea-pill-text">
        <span className="thea-pill-name">Thea</span>
        <span className="thea-state" data-state={state}>
          {t(`states.${state}`)}
        </span>
      </span>
      {count > 0 && <span className="thea-pill-count">{count}</span>}
    </button>
  )
}
