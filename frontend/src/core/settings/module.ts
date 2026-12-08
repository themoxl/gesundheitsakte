import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'settings',
  nav: [{ id: 'settings', to: '/settings', label: 'settings:nav.title', icon: 'settings', group: 'admin', order: 90 }],
  routes: [{ path: 'settings', lazy: () => import('./SettingsPage').then((m) => ({ Component: m.default })) }],
})
