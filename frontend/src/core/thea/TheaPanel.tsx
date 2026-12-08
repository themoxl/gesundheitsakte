/**
 * Thea's window (thea.md §8 TheaSeitenleiste): docked right (420 px, resizable 340 px … window − 480 px), floating
 * 440 × 660 (moved at the header) or a bottom sheet below 900 px. Always dark, never modal; Escape collapses.
 */
import { useEffect, useRef, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { IconButton, personColorVar } from '@/core/ui'
import { TheaAussagen } from './TheaAussagen'
import { TheaComposer, TheaGespraech } from './TheaGespraech'
import { TheaGhost } from './TheaGhost'
import { useThea } from './TheaRoot'
import type { TheaStatementsResponse, TheaUiState } from './types'
import { DOCK_DEFAULT, DOCK_MIN, DOCK_STEP, dockWidth, floatRect } from './windowGeometry'

export interface TheaPanelProps {
  state: TheaUiState
  statements: { data: TheaStatementsResponse | undefined; isError: boolean; isFetching: boolean }
  focusOnMount: boolean
  onOpen: (url: string) => void
}

export function TheaPanel({ state, statements, focusOnMount, onOpen }: TheaPanelProps) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const { persons } = useActivePerson()
  const input = useRef<HTMLTextAreaElement>(null)
  const panel = useRef<HTMLElement>(null)
  const resizing = useRef<number | null>(null)
  const moving = useRef<{ dx: number; dy: number; x: number; y: number } | null>(null)
  const ctx = thea.context
  const person = ctx?.personId ? persons.find((p) => p.id === ctx.personId) : undefined
  const layout = thea.narrow ? 'sheet' : thea.prefs.layout
  const maxWidth = Math.max(DOCK_MIN, thea.viewport.width - 480)

  useEffect(() => {
    if (focusOnMount) input.current?.focus()
  }, [focusOnMount])

  // --- dock width (handle on the left edge) ---------------------------------------------------------
  const setWidth = (wish: number, persist: boolean) => thea.updatePrefs({ dockWidth: dockWidth(wish, thea.viewport) }, { persist })
  const onResizeDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return
    event.preventDefault()
    resizing.current = thea.dockWidthPx
    event.currentTarget.setPointerCapture?.(event.pointerId)
    document.documentElement.setAttribute('data-thea-breite-ziehen', '')
  }
  const onResizeMove = (event: PointerEvent<HTMLDivElement>) => {
    if (resizing.current === null) return
    const width = dockWidth(thea.viewport.width - event.clientX, thea.viewport)
    resizing.current = width
    setWidth(width, false)
  }
  const onResizeUp = (event: PointerEvent<HTMLDivElement>) => {
    if (resizing.current === null) return
    setWidth(resizing.current, true)
    resizing.current = null
    event.currentTarget.releasePointerCapture?.(event.pointerId)
    document.documentElement.removeAttribute('data-thea-breite-ziehen')
  }
  const onResizeKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowLeft') setWidth(thea.dockWidthPx + DOCK_STEP, true)
    else if (event.key === 'ArrowRight') setWidth(thea.dockWidthPx - DOCK_STEP, true)
    else if (event.key === 'Home') setWidth(DOCK_DEFAULT, true)
    else return
    event.preventDefault()
    event.stopPropagation()
  }

  // --- floating window (moved at the header) --------------------------------------------------------
  const rect = floatRect(thea.prefs.position, thea.viewport)
  const onHeadDown = (event: PointerEvent<HTMLElement>) => {
    if (layout !== 'float' || event.button !== 0 || (event.target as HTMLElement).closest('button')) return
    moving.current = { dx: event.clientX - rect.left, dy: event.clientY - rect.top, x: rect.left, y: rect.top }
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }
  const onHeadMove = (event: PointerEvent<HTMLElement>) => {
    const current = moving.current
    if (!current) return
    current.x = event.clientX - current.dx
    current.y = event.clientY - current.dy
    thea.updatePrefs({ position: { x: current.x, y: current.y } }, { persist: false })
  }
  const onHeadUp = (event: PointerEvent<HTMLElement>) => {
    const current = moving.current
    if (!current) return
    moving.current = null
    event.currentTarget.releasePointerCapture?.(event.pointerId)
    const clamped = floatRect({ x: current.x, y: current.y }, thea.viewport)
    thea.updatePrefs({ position: { x: clamped.left, y: clamped.top } })
  }

  const style =
    layout === 'float'
      ? ({
          '--thea-float-x': `${rect.left}px`,
          '--thea-float-y': `${rect.top}px`,
          '--thea-float-w': `${rect.width}px`,
          '--thea-float-h': `${rect.height}px`,
        } as CSSProperties)
      : undefined

  return (
    <aside
      ref={panel}
      className="thea-panel"
      data-thea
      data-layout={layout}
      aria-label="Thea"
      style={style}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !event.defaultPrevented) {
          event.stopPropagation()
          thea.setOpen(false)
        }
      }}
    >
      {layout === 'dock' && (
        <div
          className="thea-resizer"
          role="separator"
          aria-orientation="vertical"
          aria-label={t('resize')}
          aria-valuenow={thea.dockWidthPx}
          aria-valuemin={DOCK_MIN}
          aria-valuemax={maxWidth}
          tabIndex={0}
          title={t('resize')}
          onPointerDown={onResizeDown}
          onPointerMove={onResizeMove}
          onPointerUp={onResizeUp}
          onDoubleClick={() => setWidth(DOCK_DEFAULT, true)}
          onKeyDown={onResizeKey}
        />
      )}
      <header className="thea-head" onPointerDown={onHeadDown} onPointerMove={onHeadMove} onPointerUp={onHeadUp}>
        <TheaGhost size={34} state={state} motion={thea.prefs.motion} concept={thea.prefs.concept} palette={thea.prefs.palette} />
        <div className="thea-title">
          <strong>Thea</strong>
          <span className="thea-state" data-state={state}>
            {t(`states.${state}`)}
          </span>
        </div>
        <IconButton icon="plus" label={t('newThread')} onClick={() => void thea.startNewThread().catch(() => undefined)} />
        {!thea.narrow && (
          <IconButton
            icon={layout === 'dock' ? 'external' : 'panel-right'}
            label={layout === 'dock' ? t('undock') : t('dock')}
            onClick={() => thea.updatePrefs({ layout: layout === 'dock' ? 'float' : 'dock' })}
          />
        )}
        <IconButton icon="x" label={t('collapse')} onClick={() => thea.setOpen(false)} />
      </header>
      <div className="thea-here">
        {person && <span className="person-dot" style={{ '--person': personColorVar(person.color) } as CSSProperties} aria-hidden="true" />}
        <span>
          {[person?.displayName ?? (ctx ? t('family') : null), ctx?.viewText].filter(Boolean).join(' · ') || t('noContext')}
        </span>
      </div>
      <div className="thea-body">
        <TheaAussagen data={statements.data} isError={statements.isError} isFetching={statements.isFetching} onOpen={onOpen} />
        <TheaGespraech onOpen={onOpen} />
      </div>
      <TheaComposer ref={input} />
    </aside>
  )
}
