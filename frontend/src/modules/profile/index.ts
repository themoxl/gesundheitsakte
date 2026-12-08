/**
 * Persönliche Übersicht (backend plugin `profile`): base data, insurances and cards, care team, passports and
 * where they are kept, and the emergency data at a glance - one page per person.
 */
import { defineModule } from '@/core/registry/types'
import { ProfileWidget } from './ProfileWidget'

export default defineModule({
  id: 'profile',
  // before the Notfallübersicht (order 5) in the "record" group
  nav: [{ id: 'profile', to: '/profile', label: 'profile:nav.title', icon: 'user', group: 'record', order: 2 }],
  routes: [{ path: 'profile', lazy: () => import('./ProfilePage').then((m) => ({ Component: m.default })) }],
  dashboardWidgets: [{ id: 'profile-basics', label: 'profile:widget.title', order: 15, size: 'sm', component: ProfileWidget }],
})
