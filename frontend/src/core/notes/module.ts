import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'notes',
  nav: [{ id: 'notes', to: '/notes', label: 'notes:nav.title', icon: 'note', group: 'record', order: 90 }],
  quickCapture: [{ id: 'notes-new', label: 'notes:newTitle', description: 'notes:quickHint', icon: 'note', order: 26, to: '/notes?new=1' }],
  routes: [{ path: 'notes', lazy: () => import('./NotesPage').then((m) => ({ Component: m.default })) }],
})
