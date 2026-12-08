import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'notes',
  nav: [{ id: 'notes', to: '/notes', label: 'notes:nav.title', icon: 'note', group: 'record', order: 90 }],
  routes: [{ path: 'notes', lazy: () => import('./NotesPage').then((m) => ({ Component: m.default })) }],
})
