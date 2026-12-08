import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'home',
  nav: [{ id: 'home', to: '/', label: 'home:nav.title', icon: 'home', group: 'overview', order: 0, end: true }],
  routes: [
    { index: true, lazy: () => import('./HomePage').then((m) => ({ Component: m.default })) },
    { path: 'capture/quick', lazy: () => import('./QuickCapturePage').then((m) => ({ Component: m.default })) },
  ],
})
