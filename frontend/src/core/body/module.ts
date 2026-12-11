import { defineModule } from '@/core/registry/types'
import { BodyNav } from './BodyNav'

export default defineModule({
  id: 'body',
  nav: [{ id: 'body', to: '/body', label: 'body:nav.title', icon: 'user', group: 'overview', order: 15 }],
  // The index of body areas takes the place of the main navigation while the person is on the body page.
  areaNav: { path: '/body', persistent: true, label: 'body:nav.title', component: BodyNav },
  routes: [{ path: 'body', lazy: () => import('./BodyPage').then((m) => ({ Component: m.default })) }],
})
