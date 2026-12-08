import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'providers',
  nav: [{ id: 'providers', to: '/providers', label: 'providers:nav.title', icon: 'building', group: 'admin', order: 20 }],
  routes: [{ path: 'providers', lazy: () => import('./ProvidersPage').then((m) => ({ Component: m.default })) }],
})
