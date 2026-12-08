/**
 * Immunizations module (Impfbuch): entries as recorded, status per disease from catalog rules (STIKO),
 * capture reviewer for booklet pages, quick capture tile and a start page widget.
 */
import { defineModule } from '@/core/registry/types'
import { ImmunizationsWidget } from './ImmunizationsWidget'
import { ImpfbuchReviewer } from './ImpfbuchReviewer'

const page = () => import('./ImmunizationsPage').then((m) => ({ Component: m.default }))

export default defineModule({
  id: 'immunizations',
  nav: [{ id: 'immunizations', to: '/immunizations', label: 'immunizations:nav.title', icon: 'shield', group: 'record', order: 40 }],
  routes: [
    { path: 'immunizations', lazy: page },
    { path: 'immunizations/:immunizationId', lazy: page },
  ],
  quickCapture: [
    {
      id: 'immunization',
      label: 'immunizations:quick.label',
      description: 'immunizations:quick.hint',
      icon: 'shield',
      order: 70,
      to: '/immunizations?new=1',
    },
  ],
  captureReviewers: [{ kind: 'immunizations.impfbuch_page', component: ImpfbuchReviewer }],
  dashboardWidgets: [{ id: 'immunizations-due', label: 'immunizations:widget.title', order: 40, component: ImmunizationsWidget }],
})
