/**
 * Medications: medications as prescribed, BMP-style schedule, printable plan, Medikationsplan scan
 * (Bundeseinheitlicher Medikationsplan), reviewers for the BMP barcode and the plan photo.
 * Contract: src/core/registry/types.ts (FrontendModule). Record only - no dosing advice.
 */
import { defineModule } from '@/core/registry/types'
import { BmpReviewer, PlanPhotoReviewer } from './BmpReviewer'
import { MedicationsWidget } from './MedicationsWidget'

export default defineModule({
  id: 'medications',
  nav: [{ id: 'medications', to: '/medications', label: 'medications:nav.title', icon: 'pill', group: 'medication', order: 10 }],
  routes: [
    { path: 'medications', lazy: () => import('./MedicationsPage').then((m) => ({ Component: m.default })) },
    { path: 'medications/plan', lazy: () => import('./PlanPage').then((m) => ({ Component: m.default })) },
    { path: 'medications/scan', lazy: () => import('./BmpScanPage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    {
      id: 'medications-bmp',
      label: 'medications:quick.bmp',
      description: 'medications:quick.bmpHint',
      icon: 'pill',
      order: 60,
      to: '/medications/scan',
    },
  ],
  captureReviewers: [
    { kind: 'medications.bmp', component: BmpReviewer },
    { kind: 'medications.plan_photo', component: PlanPhotoReviewer },
  ],
  dashboardWidgets: [{ id: 'medications-current', label: 'medications:widget.title', order: 30, component: MedicationsWidget }],
})
