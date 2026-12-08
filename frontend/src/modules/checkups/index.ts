/**
 * Vorsorge (checkups): catalog-based due dates, children's U-Untersuchungen, Zahn-Bonusheft.
 * Contract: src/core/registry/types.ts (FrontendModule).
 */
import { defineModule } from '@/core/registry/types'
import { CheckupsWidget } from './CheckupsWidget'

export default defineModule({
  id: 'checkups',
  nav: [{ id: 'checkups', to: '/checkups', label: 'checkups:nav.title', icon: 'stethoscope', group: 'medication', order: 30 }],
  routes: [
    { path: 'checkups', lazy: () => import('./CheckupsPage').then((m) => ({ Component: m.default })) },
    { path: 'checkups/bonus', lazy: () => import('./BonusPage').then((m) => ({ Component: m.default })) },
  ],
  dashboardWidgets: [{ id: 'checkups-due', label: 'checkups:widget.title', order: 40, component: CheckupsWidget }],
})
