import { defineModule } from '@/core/registry/types'

export default defineModule({
  id: 'trends',
  // Gesundheitsverläufe sind in der gemeinsamen Bereichsnavigation Vitalwerte & Herz erreichbar.
  routes: [{ path: 'trends', lazy: () => import('./TrendsPage').then((m) => ({ Component: m.default })) }],
})
