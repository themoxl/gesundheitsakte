/**
 * Imaging module (plan.md phase 6, DICOM-Viewer port): DICOM library + import, viewer with windowing,
 * review (marks, comments, checklist, progress, backup), report links and the AI source basket with egress preview.
 */
import { defineModule } from '@/core/registry/types'
import { ImagingAreaNav } from './ImagingAreaNav'
import { ImagingWidget } from './ImagingWidget'

export default defineModule({
  id: 'imaging',
  nav: [{ id: 'imaging', to: '/imaging', label: 'imaging:nav.title', icon: 'scan', group: 'imaging', order: 10 }],
  // the viewer gets its own left sidebar (series list); the library keeps the global menu
  areaNav: { path: '/imaging/studies', persistent: true, label: 'imaging:nav.title', component: ImagingAreaNav },
  routes: [
    { path: 'imaging', lazy: () => import('./ImagingLibraryPage').then((m) => ({ Component: m.default })) },
    { path: 'imaging/studies/:studyId', lazy: () => import('./ViewerPage').then((m) => ({ Component: m.default })) },
  ],
  dashboardWidgets: [{ id: 'imaging-recent', label: 'imaging:widget.title', order: 600, size: 'sm', component: ImagingWidget }],
})
