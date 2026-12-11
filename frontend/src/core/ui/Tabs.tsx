import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cx } from './cx'

export interface TabItem {
  id: string
  label: ReactNode
  count?: number
}

export interface TabsProps {
  tabs: TabItem[]
  active: string
  onChange: (id: string) => void
  side?: boolean
  label?: string
  /** Optional shared prefix and panel id for a surrounding accessible tabpanel. */
  idBase?: string
  panelId?: string
}

/** `.tabs[role=tablist]` with roving tabindex and arrow keys. Pass panelId/idBase for linked panels. */
export function Tabs({ tabs, active, onChange, side, label, idBase, panelId }: TabsProps) {
  const generated = useId()
  const base = idBase ?? generated
  const refs = useRef<Array<HTMLButtonElement | null>>([])
  const onKey = (event: KeyboardEvent, index: number) => {
    const delta = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (event.key === 'Home' || event.key === 'End' || delta) {
      event.preventDefault()
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + delta + tabs.length) % tabs.length
      onChange(tabs[next].id)
      refs.current[next]?.focus()
    }
  }
  return (
    <div className={cx('tabs', side && 'side-tabs')} role="tablist" aria-label={label}>
      {tabs.map((tab, index) => (
        <button
          key={tab.id}
          ref={(el) => {
            refs.current[index] = el
          }}
          type="button"
          role="tab"
          id={`${base}-${tab.id}`}
          aria-selected={tab.id === active}
          aria-controls={tab.id === active ? panelId : undefined}
          tabIndex={tab.id === active ? 0 : -1}
          onClick={() => onChange(tab.id)}
          onKeyDown={(e) => onKey(e, index)}
        >
          {tab.label}
          {tab.count !== undefined && <span className="count">{tab.count}</span>}
        </button>
      ))}
    </div>
  )
}
