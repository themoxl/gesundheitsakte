import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'persons',
  nav: [{ id: 'persons', to: '/persons', label: 'persons:nav.title', icon: 'users', group: 'admin', order: 10 }],
  routes: [{ path: 'persons', lazy: () => import('./PersonsPage').then((m) => ({ Component: m.default })) }],
})
