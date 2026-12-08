/**
 * App shell (docs/design.md §2):
 * .app-frame > .topbar + [.demo-banner] + .workspace[data-left][data-right][data-drawer] > .sidebar-left + .main + .sidebar-right
 * Thea is docked outside (fixed); the frame makes room via `data-thea-docked` on <html>.
 *
 * - Top bar search: `<TopbarSearch />` from `@/core/search` (live hits, Ctrl/Cmd+K).
 * - Demo banner when `GET /api/v1/demo/status` says `demo: true` (module `demo`; absent module = no banner).
 * - Offline frame when the server is unreachable: only `/emergency` (offline copy of this device) renders.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, matchPath, Navigate, Outlet, useLocation } from 'react-router-dom'
import { apiFetch } from '@/core/api'
import { authKeys, useAuth } from '@/core/auth/AuthProvider'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { modules } from '@/core/registry'
import { TopbarSearch } from '@/core/search'
import { TheaDock } from '@/core/thea'
import { useThea } from '@/core/thea/TheaRoot'
import { Badge, Button, EmptyState, Icon, LoadingLine, personColorVar } from '@/core/ui'
import { LeftNav } from './LeftNav'
import { useLayout } from './LayoutProvider'
import { PersonSwitcher, ThemeMenu, UserMenu } from './Menus'
import { Resizer } from './Resizer'

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  return el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || Boolean(el.closest('[data-thea]'))
}

function TopBar() {
  const { t } = useTranslation()
  const layout = useLayout()
  const thea = useThea()
  return (
    <header className="topbar">
      <button
        type="button"
        className="topbar-tool mobile-menu"
        aria-label={t('common:shell.menu')}
        aria-expanded={layout.drawer === 'left'}
        onClick={() => layout.setDrawer(layout.drawer === 'left' ? '' : 'left')}
      >
        <Icon name="menu" />
      </button>
      <Link to="/" className="topbar-brand">
        <Icon name="brand" />
        <span className="topbar-label">{t('common:appName')}</span>
      </Link>
      <span className="topbar-sep" />
      <PersonSwitcher />
      <TopbarSearch />
      <span className="spacer" />
      <Link to="/capture/quick" className="topbar-tool" title={t('common:shell.capture')}>
        <Icon name="plus" />
        <span className="topbar-label">{t('common:shell.capture')}</span>
      </Link>
      <button type="button" className="topbar-tool panel-toggle" aria-pressed={layout.left !== 'hidden'} title={t('common:shell.toggleLeft')} onClick={layout.toggleLeft}>
        <Icon name="panel-left" />
      </button>
      {layout.contextCount > 0 && (
        <button type="button" className="topbar-tool panel-toggle" aria-pressed={layout.right === 'open'} title={t('common:shell.toggleRight')} onClick={layout.toggleRight}>
          <Icon name="panel-right" />
        </button>
      )}
      <ThemeMenu />
      <UserMenu />
      <button type="button" className="topbar-tool" aria-pressed={thea.open} title="Thea (Alt+T)" onClick={thea.toggle}>
        <Icon name="sparkle" />
        <span className="topbar-label">Thea</span>
      </button>
    </header>
  )
}

interface DemoStatus {
  demo: boolean
  label?: string | null
}

/** `GET /api/v1/demo/status` (no login needed). A missing demo module or any error means "no banner". */
function useDemoStatus(enabled: boolean): boolean {
  const status = useQuery({
    queryKey: ['demo', 'status'],
    queryFn: async (): Promise<DemoStatus> => (await apiFetch('/api/v1/demo/status')).json() as Promise<DemoStatus>,
    enabled,
    staleTime: 600_000,
    retry: false,
  })
  return status.data?.demo === true
}

function DemoBanner() {
  const { t } = useTranslation()
  return (
    <div className="demo-banner note-strip info" role="status">
      <Icon name="info" />
      <p>{t('common:shell.demoBanner')}</p>
    </div>
  )
}

/**
 * Server unreachable (PWA started offline): no navigation, no Thea, no person data from the server. Only the
 * emergency summary route renders - it shows the offline copies saved on this device (module `emergency`).
 */
function OfflineFrame() {
  const { t } = useTranslation()
  const location = useLocation()
  const queryClient = useQueryClient()
  const retry = () => void queryClient.invalidateQueries({ queryKey: authKeys.status })
  const onEmergency = location.pathname === '/emergency' || location.pathname.startsWith('/emergency/')
  return (
    <div className="app-frame offline-frame">
      <header className="topbar">
        <Link to="/emergency" className="topbar-brand">
          <Icon name="brand" />
          <span className="topbar-label">{t('common:appName')}</span>
        </Link>
        <span className="topbar-sep" />
        <Badge tone="neutral">{t('common:shell.offline')}</Badge>
        <span className="spacer" />
        <Button size="small" variant="ghost" icon="refresh" onClick={retry}>
          {t('common:shell.retry')}
        </Button>
      </header>
      <main className="main offline-main" id="main">
        {onEmergency ? (
          <Outlet />
        ) : (
          <div className="page-body">
            <EmptyState
              icon="alert"
              title={t('common:shell.offlineTitle')}
              text={t('common:shell.offlineText')}
              action={
                <Link className="btn primary" to="/emergency">
                  {t('common:shell.offlineEmergency')}
                </Link>
              }
            />
          </div>
        )}
      </main>
    </div>
  )
}

export function AppShell() {
  const { t } = useTranslation()
  const auth = useAuth()
  const location = useLocation()
  const layout = useLayout()
  const { person } = useActivePerson()
  const workspaceRef = useRef<HTMLDivElement>(null)
  const areaToggleRef = useRef<HTMLButtonElement>(null)
  const areaOpenerRef = useRef<{ button: HTMLButtonElement; mobile: boolean } | null>(null)
  const mainRef = useRef<HTMLElement>(null)
  const [globalNavPath, setGlobalNavPath] = useState<string | null>(null)
  const { setDrawer, toggleLeft, toggleRight, drawer } = layout
  const demo = useDemoStatus(auth.authenticated)
  const areaNav = modules.find((module) => module.areaNav && matchPath({ path: module.areaNav.path, end: false }, location.pathname))?.areaNav
  const AreaNavigation = areaNav?.component
  const showArea = AreaNavigation !== undefined && globalNavPath !== location.pathname
  const navToggleLabel = showArea ? t('common:shell.allAreas') : areaNav ? t(areaNav.label) : ''

  function chooseDestination() {
    setGlobalNavPath(null)
    setDrawer('')
  }

  function openAreaNav(button: HTMLButtonElement) {
    const mobile = (workspaceRef.current?.getBoundingClientRect().width || window.innerWidth) <= 720
    areaOpenerRef.current = { button, mobile }
    setGlobalNavPath(null)
    if (mobile) setDrawer('left')
    else layout.setLeft('full')
  }

  useLayoutEffect(() => {
    const opener = areaOpenerRef.current
    if (!opener) return
    if (opener.mobile && drawer !== 'left') {
      areaOpenerRef.current = null
      if (opener.button.isConnected) opener.button.focus()
      return
    }
    if (!opener.mobile) areaOpenerRef.current = null
    areaToggleRef.current?.focus()
    if (document.activeElement === areaToggleRef.current) return
    const frame = requestAnimationFrame(() => areaToggleRef.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [drawer, layout.left])

  // Close the phone drawer on navigation
  useEffect(() => {
    setGlobalNavPath(null)
    if (drawer) setDrawer('')
    mainRef.current?.scrollTo?.(0, 0)
  }, [location.pathname]) // eslint-disable-line react-hooks/exhaustive-deps -- only on navigation

  // [ and ] toggle the sidebars, Escape closes the drawer (never in inputs or inside Thea)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) return
      if (event.key === '[') toggleLeft()
      else if (event.key === ']') toggleRight()
      else if (event.key === 'Escape' && drawer) setDrawer('')
      else return
      event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggleLeft, toggleRight, drawer, setDrawer])

  if (auth.loading) return <LoadingLine label={t('common:state.loading')} />
  if (auth.offline) return <OfflineFrame />
  if (auth.needsSetup) return <Navigate to="/setup" replace />
  if (!auth.authenticated) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />

  const frameStyle = { '--person': personColorVar(person?.color) } as CSSProperties
  const workspaceStyle = {
    '--sidebar-left-w': `${layout.leftWidth}px`,
    '--sidebar-right-w': `${layout.rightWidth}px`,
  } as CSSProperties

  return (
    <div className="app-frame" style={frameStyle}>
      <TopBar />
      {demo && <DemoBanner />}
      <div ref={workspaceRef} className="workspace" data-left={layout.left} data-right={layout.right} data-drawer={layout.drawer} style={workspaceStyle}>
        <aside className="sidebar sidebar-left" id="app-left-sidebar" aria-label={t('common:shell.menu')}>
          <div className="sidebar-body">
            {areaNav && (
              <button
                ref={areaToggleRef}
                type="button"
                className="nav-item area-nav-toggle"
                title={navToggleLabel}
                aria-label={navToggleLabel}
                onClick={() => setGlobalNavPath(showArea ? location.pathname : null)}
              >
                <Icon name={showArea ? 'chevron-left' : 'chevron-right'} />
                <span className="nav-label">{navToggleLabel}</span>
              </button>
            )}
            {showArea && AreaNavigation
              ? <AreaNavigation onNavigate={chooseDestination} />
              : <LeftNav onNavigate={areaNav ? chooseDestination : undefined} />}
            <section className="sidebar-slot" ref={layout.setLeftSlot} />
          </div>
          <Resizer
            side="left"
            width={layout.leftWidth}
            onWidth={layout.setLeftWidth}
            defaultWidth={248}
            onToggle={() => layout.setLeft(layout.left === 'full' ? 'mini' : 'full')}
            label={t('common:shell.toggleLeft')}
          />
        </aside>
        <main ref={mainRef} className={layout.fill ? 'main fill' : 'main'} id="main">
          <Outlet context={areaNav ? { openAreaNav, drawer } : undefined} />
        </main>
        {layout.contextCount > 0 && (
          <aside className="sidebar sidebar-right" aria-label={t('common:shell.sidePanel')}>
            <div className="context-panel" ref={layout.setRightBody} />
            <Resizer
              side="right"
              width={layout.rightWidth}
              onWidth={layout.setRightWidth}
              defaultWidth={360}
              onToggle={() => layout.setRight('hidden')}
              label={t('common:shell.toggleRight')}
            />
          </aside>
        )}
        <div className="nav-scrim" onClick={() => layout.setDrawer('')} />
      </div>
      <TheaDock />
    </div>
  )
}
