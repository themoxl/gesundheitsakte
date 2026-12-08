import { defineModule } from '@/core/registry/types'
import { useSearchHotkey } from './useSearchHotkey'

/**
 * Nav entry "Suche" + route `/search`.
 *
 * The global Ctrl/Cmd+K hotkey is installed through this nav item's `useCount` hook: LeftNav renders it on every
 * page inside the router, and the module contract has no other always-mounted slot. The hook only registers a
 * keydown listener and returns `null` (no badge). Once `TopbarSearch` is wired into the AppShell (integration),
 * it registers the hotkey itself and this hook simply defers to it (`defaultPrevented`).
 */
function useSearchNavHotkey() {
  useSearchHotkey()
  return null
}

export default defineModule({
  id: 'search',
  nav: [{ id: 'search', to: '/search', label: 'search:nav.title', icon: 'search', group: 'overview', order: 5, useCount: useSearchNavHotkey }],
  routes: [{ path: 'search', lazy: () => import('./SearchPage').then((m) => ({ Component: m.default })) }],
})
