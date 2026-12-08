/**
 * Shell layout state (docs/design.md §2): left full|mini|hidden, right open|hidden, widths, phone drawer,
 * `.main.fill`, and portal targets for <SidebarSlot> (left) and <ContextPanel> (right).
 * Persisted per device in localStorage `gesundheitsakte.layout.v1` = {left, right, leftWidth, rightWidth}.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

export type LeftState = 'full' | 'mini' | 'hidden'
export type RightState = 'open' | 'hidden'
export type DrawerState = 'left' | 'right' | ''

interface Persisted {
  left: LeftState
  right: RightState
  leftWidth: number
  rightWidth: number
}

const STORAGE_KEY = 'gesundheitsakte.layout.v1'
const DEFAULTS: Persisted = { left: 'full', right: 'open', leftWidth: 248, rightWidth: 360 }
export const LEFT_LIMITS = [200, 360] as const
export const RIGHT_LIMITS = [300, 560] as const

const clamp = (value: number, [min, max]: readonly [number, number]) => Math.min(max, Math.max(min, value))

function load(): Persisted {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}') as Partial<Persisted>
    return {
      left: raw.left === 'mini' || raw.left === 'hidden' ? raw.left : 'full',
      right: raw.right === 'hidden' ? 'hidden' : 'open',
      leftWidth: typeof raw.leftWidth === 'number' ? clamp(raw.leftWidth, LEFT_LIMITS) : DEFAULTS.leftWidth,
      rightWidth: typeof raw.rightWidth === 'number' ? clamp(raw.rightWidth, RIGHT_LIMITS) : DEFAULTS.rightWidth,
    }
  } catch {
    return DEFAULTS
  }
}

export interface LayoutState extends Persisted {
  /** `undefined` until first use on the phone (prevents drawers sliding on load) */
  drawer: DrawerState | undefined
  fill: boolean
  contextCount: number
  leftSlot: HTMLElement | null
  rightBody: HTMLElement | null
  setLeft: (state: LeftState) => void
  setRight: (state: RightState) => void
  toggleLeft: () => void
  toggleRight: () => void
  setLeftWidth: (px: number) => void
  setRightWidth: (px: number) => void
  setDrawer: (state: DrawerState) => void
  setFill: (fill: boolean) => void
  registerContext: () => () => void
  setLeftSlot: (el: HTMLElement | null) => void
  setRightBody: (el: HTMLElement | null) => void
}

const LayoutContext = createContext<LayoutState | null>(null)

export function LayoutProvider({ children }: { children: ReactNode }) {
  const [persisted, setPersisted] = useState<Persisted>(load)
  const [drawer, setDrawerState] = useState<DrawerState | undefined>(undefined)
  const [fill, setFill] = useState(false)
  const [contextCount, setContextCount] = useState(0)
  const [leftSlot, setLeftSlot] = useState<HTMLElement | null>(null)
  const [rightBody, setRightBody] = useState<HTMLElement | null>(null)

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(persisted))
    } catch {
      /* storage blocked */
    }
  }, [persisted])

  const update = useCallback((patch: Partial<Persisted>) => setPersisted((p) => ({ ...p, ...patch })), [])
  const registerContext = useCallback(() => {
    setContextCount((c) => c + 1)
    return () => setContextCount((c) => c - 1)
  }, [])

  const value = useMemo<LayoutState>(
    () => ({
      ...persisted,
      drawer,
      fill,
      contextCount,
      leftSlot,
      rightBody,
      setLeft: (left) => update({ left }),
      setRight: (right) => update({ right }),
      toggleLeft: () => update({ left: persisted.left === 'full' ? 'mini' : persisted.left === 'mini' ? 'hidden' : 'full' }),
      toggleRight: () => update({ right: persisted.right === 'open' ? 'hidden' : 'open' }),
      setLeftWidth: (px) => update({ leftWidth: clamp(px, LEFT_LIMITS) }),
      setRightWidth: (px) => update({ rightWidth: clamp(px, RIGHT_LIMITS) }),
      setDrawer: setDrawerState,
      setFill,
      registerContext,
      setLeftSlot,
      setRightBody,
    }),
    [persisted, drawer, fill, contextCount, leftSlot, rightBody, update, registerContext],
  )
  return <LayoutContext.Provider value={value}>{children}</LayoutContext.Provider>
}

export function useLayout(): LayoutState {
  const value = useContext(LayoutContext)
  if (!value) throw new Error('useLayout outside LayoutProvider')
  return value
}
