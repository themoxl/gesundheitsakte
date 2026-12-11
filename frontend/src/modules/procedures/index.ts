/** Procedures (Untersuchungen und Befunde) – frontend module (backend plugin `procedures`). */
import { defineModule } from '@/core/registry/types'
import { HearingReviewer } from './hearing/HearingReviewer'
import { ProcedureReviewer } from './ProcedureReviewer'

export default defineModule({
  id: 'procedures',
  nav: [{ id: 'procedures', to: '/procedures', label: 'procedures:nav.title', icon: 'scan', group: 'record', order: 30 }],
  routes: [
    { path: 'procedures', lazy: () => import('./ProceduresPage').then((m) => ({ Component: m.default })) },
    { path: 'procedures/:procedureId', lazy: () => import('./ProceduresPage').then((m) => ({ Component: m.default })) },
    { path: 'procedures/:procedureId/hearing', lazy: () => import('./hearing/HearingPage').then((m) => ({ Component: m.default })) },
  ],
  bodyActions: [{ id: 'hearing', areas: ['ear'], label: 'procedures:hearing.create', icon: 'activity', to: '/procedures?new=hearing' }],
  captureReviewers: [
    { kind: 'procedures.befund', component: ProcedureReviewer },
    { kind: 'procedures.hearing', component: HearingReviewer },
  ],
})
