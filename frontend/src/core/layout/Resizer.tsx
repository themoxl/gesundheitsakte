import { useRef, type KeyboardEvent, type PointerEvent } from 'react'

export interface ResizerProps {
  /** current width in px */
  width: number
  onWidth: (px: number) => void
  /** 'left' sidebar grows to the right, 'right' sidebar grows to the left */
  side: 'left' | 'right'
  onToggle?: () => void
  defaultWidth: number
  label: string
}

/** `.panel-resizer`: drag, ←/→ ±16 px (Shift ±48), Home = default width, double click toggles. */
export function Resizer({ width, onWidth, side, onToggle, defaultWidth, label }: ResizerProps) {
  const start = useRef<{ x: number; width: number } | null>(null)
  const sign = side === 'left' ? 1 : -1
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    start.current = { x: event.clientX, width }
    event.currentTarget.setPointerCapture(event.pointerId)
    event.currentTarget.classList.add('dragging')
    document.documentElement.classList.add('resizing-panels')
  }
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!start.current) return
    onWidth(start.current.width + sign * (event.clientX - start.current.x))
  }
  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    start.current = null
    event.currentTarget.classList.remove('dragging')
    document.documentElement.classList.remove('resizing-panels')
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 48 : 16
    if (event.key === 'ArrowRight') onWidth(width + sign * step)
    else if (event.key === 'ArrowLeft') onWidth(width - sign * step)
    else if (event.key === 'Home') onWidth(defaultWidth)
    else return
    event.preventDefault()
  }
  return (
    <div
      className="panel-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={width}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onKeyDown={onKeyDown}
      onDoubleClick={onToggle}
    />
  )
}
