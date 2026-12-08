import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'journal',
  nav: [{ id: 'journal', to: '/journal', label: 'journal:nav.title', icon: 'calendar', group: 'measurements', order: 50 }],
  routes: [{ path: 'journal', lazy: () => import('./JournalPage').then((m) => ({ Component: m.default })) }],
  quickCapture: [{ id: 'journal-new', label: 'journal:actions.new', description: 'journal:quickHint', icon: 'note', order: 25, to: '/journal?new=1' }],
})
