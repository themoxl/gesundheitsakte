/**
 * Hausapotheke (pharmacy): packages of the persons and of the household, expiry states, package scan
 * (IFA/GS1 DataMatrix, PZN Code 39), Reichweite of medications. Contract: src/core/registry/types.ts.
 * The scanner comes from `@/modules/medications/shared` (one-way import).
 */
import { defineModule } from '@/core/registry/types'
import { PackagePhotoReviewer } from './PackagePhotoReviewer'
import { PharmacySettings } from './PharmacySettings'
import { PharmacyWidget } from './PharmacyWidget'

export default defineModule({
  id: 'pharmacy',
  nav: [{ id: 'pharmacy', to: '/pharmacy', label: 'pharmacy:nav.title', icon: 'box', group: 'medication', order: 20 }],
  routes: [
    { path: 'pharmacy', lazy: () => import('./PharmacyPage').then((m) => ({ Component: m.default })) },
    { path: 'pharmacy/scan', lazy: () => import('./ScanPage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    {
      id: 'pharmacy-scan',
      label: 'pharmacy:quick.scan',
      description: 'pharmacy:quick.scanHint',
      icon: 'scan',
      order: 40,
      to: '/pharmacy/scan',
    },
  ],
  captureReviewers: [{ kind: 'pharmacy.package_photo', component: PackagePhotoReviewer }],
  settingsPanels: [{ id: 'pharmacy', label: 'pharmacy:settings.title', order: 40, component: PharmacySettings }],
  dashboardWidgets: [{ id: 'pharmacy-expiry', label: 'pharmacy:widget.title', order: 35, component: PharmacyWidget }],
})
