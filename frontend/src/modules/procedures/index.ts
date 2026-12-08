/** Procedures (Untersuchungen und Befunde) – frontend module (backend plugin `procedures`). */
import { defineModule } from '@/core/registry/types'
import { ProcedureReviewer } from './ProcedureReviewer'

export default defineModule({
  id: 'procedures',
  nav: [{ id: 'procedures', to: '/procedures', label: 'procedures:nav.title', icon: 'scan', group: 'record', order: 30 }],
  routes: [
    { path: 'procedures', lazy: () => import('./ProceduresPage').then((m) => ({ Component: m.default })) },
    { path: 'procedures/:procedureId', lazy: () => import('./ProceduresPage').then((m) => ({ Component: m.default })) },
  ],
  captureReviewers: [{ kind: 'procedures.befund', component: ProcedureReviewer }],
})
