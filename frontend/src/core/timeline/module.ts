import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'timeline',
  nav: [{ id: 'timeline', to: '/timeline', label: 'timeline:nav.title', icon: 'timeline', group: 'overview', order: 10 }],
  routes: [{ path: 'timeline', lazy: () => import('./TimelinePage').then((m) => ({ Component: m.default })) }],
})
