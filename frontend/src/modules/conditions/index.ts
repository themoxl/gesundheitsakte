/**
 * Conditions module (Diagnosen): diagnoses as recorded, optional ICD-10-GM code as printed,
 * capture reviewer for doctor's letters, settings panel for the local ICD-10-GM import.
 */
import { defineModule } from '@/core/registry/types'
import { ArztbriefReviewer } from './ArztbriefReviewer'
import { IcdSettings } from './IcdSettings'

const page = () => import('./ConditionsPage').then((m) => ({ Component: m.default }))

export default defineModule({
  id: 'conditions',
  nav: [{ id: 'conditions', to: '/conditions', label: 'conditions:nav.title', icon: 'stethoscope', group: 'record', order: 10 }],
  routes: [
    { path: 'conditions', lazy: page },
    { path: 'conditions/:conditionId', lazy: page },
  ],
  captureReviewers: [{ kind: 'conditions.arztbrief', component: ArztbriefReviewer }],
  settingsPanels: [{ id: 'conditions', label: 'conditions:settings.title', order: 20, component: IcdSettings }],
})
