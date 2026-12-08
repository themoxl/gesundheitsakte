import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'

export interface PopoverProps {
  anchor: RefObject<HTMLElement | null>
  open: boolean
  onClose: () => void
  children: ReactNode
  align?: 'start' | 'end'
  label?: string
  role?: 'menu' | 'dialog' | 'listbox'
}

/** `.popover` anchored below an element. Closes on outside click and Escape; arrow keys move between items. */
export function Popover({ anchor, open, onClose, children, align = 'start', label, role = 'menu' }: PopoverProps) {
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ top: number; left?: number; right?: number }>({ top: 0 })

  useLayoutEffect(() => {
    if (!open || !anchor.current) return
    const rect = anchor.current.getBoundingClientRect()
    setPos(
      align === 'end'
        ? { top: rect.bottom + 4, right: Math.max(8, window.innerWidth - rect.right) }
        : { top: rect.bottom + 4, left: Math.max(8, rect.left) },
    )
  }, [open, anchor, align])

  useEffect(() => {
    if (!open) return
    const first = ref.current?.querySelector<HTMLElement>('[role^="menuitem"], button, [tabindex="0"]')
    first?.focus()
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node
      if (!ref.current?.contains(target) && !anchor.current?.contains(target)) onClose()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
        anchor.current?.focus()
      }
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])
        if (!items.length) return
        event.preventDefault()
        const index = items.indexOf(document.activeElement as HTMLElement)
        const next = event.key === 'ArrowDown' ? (index + 1) % items.length : (index - 1 + items.length) % items.length
        items[next].focus()
      }
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [open, onClose, anchor])

  if (!open) return null
  return createPortal(
    <div ref={ref} className="popover" role={role} aria-label={label} style={{ position: 'fixed', ...pos, minWidth: 220 }}>
      {children}
    </div>,
    document.body,
  )
}
