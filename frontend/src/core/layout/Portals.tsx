/**
 * Page-owned content that renders inside the shell:
 *   <ContextPanel tabs={[{id:'details', ...}]} />  -> right sidebar (Details · Quelle · Notizen)
 *   <SidebarSlot>…</SidebarSlot>                     -> `.sidebar-slot` in the left sidebar (sources of the page)
 *   <Page title=… actions=… fill>                     -> `.page-head` + `.page-body` (fill = `.main.fill`)
 */
import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useOutletContext } from 'react-router-dom'
import { Button, IconButton, Tabs } from '@/core/ui'
import { useLayout } from './LayoutProvider'

export interface ContextTab {
  id: 'details' | 'source' | 'notes' | string
  /** Defaults to `common:shell.tabs.<id>` for details/source/notes */
  label?: ReactNode
  content: ReactNode
}

export interface ContextPanelProps {
  tabs: ContextTab[]
  /** Controlled active tab (optional) */
  active?: string
  onActiveChange?: (id: string) => void
  /** Phone: open the full-screen drawer when this value changes to true (e.g. a row was selected) */
  openOnPhone?: boolean
}

/** Fills the right sidebar. The sidebar only exists while at least one ContextPanel is mounted. */
export function ContextPanel({ tabs, active, onActiveChange, openOnPhone }: ContextPanelProps) {
  const layout = useLayout()
  const { t } = useTranslation()
  const [internal, setInternal] = useState(tabs[0]?.id ?? 'details')
  const current = active ?? internal
  const { registerContext, setDrawer } = layout

  useEffect(() => registerContext(), [registerContext])
  useEffect(() => {
    if (openOnPhone && window.matchMedia('(max-width: 720px)').matches) setDrawer('right')
  }, [openOnPhone, setDrawer])

  if (!layout.rightBody) return null
  const change = (id: string) => {
    setInternal(id)
    onActiveChange?.(id)
  }
  const selected = tabs.find((tab) => tab.id === current) ?? tabs[0]
  return createPortal(
    <div className="context-panel">
      <div className="context-head">
        <IconButton icon="chevron-left" label={t('common:actions.back')} className="mobile-menu" onClick={() => setDrawer('')} />
        <div className="context-tabs">
          <Tabs
            side
            label={t('common:shell.sidePanel')}
            active={selected?.id ?? ''}
            onChange={change}
            tabs={tabs.map((tab) => ({ id: tab.id, label: tab.label ?? t(`common:shell.tabs.${tab.id}`, { defaultValue: tab.id }) }))}
          />
        </div>
      </div>
      <div className="sidebar-body" role="tabpanel">
        {selected?.content}
      </div>
    </div>,
    layout.rightBody,
  )
}

/** Content for the left sidebar slot (`.sidebar-slot`), e.g. filters, page thumbnails, review queue. */
export function SidebarSlot({ children }: { children: ReactNode }) {
  const { leftSlot } = useLayout()
  if (!leftSlot) return null
  return createPortal(children, leftSlot)
}

/** Opens the area's sidebar when the main workspace hides or collapses it. */
export function AreaNavButton({ children }: { children: ReactNode }) {
  const area = useOutletContext<{ openAreaNav: (button: HTMLButtonElement) => void; drawer: string | undefined } | null>()
  if (!area) return null
  return (
    <Button size="small" icon="menu" className="area-nav-trigger" aria-controls="app-left-sidebar"
      aria-expanded={area.drawer === 'left'} onClick={(event) => area.openAreaNav(event.currentTarget)}>
      {children}
    </Button>
  )
}

export interface PageProps {
  title: ReactNode
  breadcrumb?: ReactNode
  actions?: ReactNode
  /** Viewer/review/matrix pages: `.main.fill`, the page body does not scroll, panes do */
  fill?: boolean
  children: ReactNode
}

export function Page({ title, breadcrumb, actions, fill = false, children }: PageProps) {
  const { setFill } = useLayout()
  useEffect(() => {
    setFill(fill)
    return () => setFill(false)
  }, [fill, setFill])
  return (
    <>
      <div className="page-head">
        {breadcrumb ? <nav className="breadcrumb" aria-label="Breadcrumb">{breadcrumb}</nav> : null}
        <h1>{title}</h1>
        {actions && <div className="page-actions">{actions}</div>}
      </div>
      <div className="page-body">{children}</div>
    </>
  )
}
