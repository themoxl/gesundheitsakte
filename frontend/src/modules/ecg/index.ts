import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'ecg',
  // Das EKG gehört zur gemeinsamen Navigation Vitalwerte & Herz (Herz und Kreislauf).
  routes: [
    { path: 'ecg', lazy: () => import('./EcgPage').then((m) => ({ Component: m.default })) },
    { path: 'ecg/:examId', lazy: () => import('./EcgPage').then((m) => ({ Component: m.default })) },
  ],
})
