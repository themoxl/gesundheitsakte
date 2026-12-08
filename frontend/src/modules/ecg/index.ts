import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'ecg',
  nav: [{ id: 'ecg', to: '/ecg', label: 'ecg:nav.title', icon: 'activity', group: 'measurements', order: 30 }],
  routes: [
    { path: 'ecg', lazy: () => import('./EcgPage').then((m) => ({ Component: m.default })) },
    { path: 'ecg/:examId', lazy: () => import('./EcgPage').then((m) => ({ Component: m.default })) },
  ],
})
