/** Allergies (Allergien und Unverträglichkeiten) – frontend module (backend plugin `allergies`). */
import { defineModule } from '@/core/registry/types'
import { AllergyReviewer } from './AllergyReviewer'

export default defineModule({
  id: 'allergies',
  nav: [{ id: 'allergies', to: '/allergies', label: 'allergies:nav.title', icon: 'clipboard', group: 'record', order: 20 }],
  routes: [
    { path: 'allergies', lazy: () => import('./AllergiesPage').then((m) => ({ Component: m.default })) },
    { path: 'allergies/:allergyId', lazy: () => import('./AllergiesPage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    {
      id: 'allergy',
      label: 'allergies:quick.label',
      description: 'allergies:quick.hint',
      icon: 'clipboard',
      order: 60,
      to: '/allergies?new=1',
    },
  ],
  captureReviewers: [{ kind: 'allergies.allergiepass', component: AllergyReviewer }],
})
