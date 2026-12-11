/**
 * Labs module (Labor): matrix, trends with reference band, compare, manual entry, CSV import + review,
 * derived markers, dashboard widget, unit-system setting. Backend plugin: `labs` (/api/v1/labs).
 */
import { useQuery } from '@tanstack/react-query'
import { api, unwrap } from '@/core/api'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { defineModule } from '@/core/registry/types'
import { labKeys } from './api'
import { LabNav } from './LabNav'
import { LabReportReviewer } from './LabReportReviewer'
import { LabSettings } from './LabSettings'
import { LatestLabsWidget } from './LatestLabsWidget'

/** Nav counter: unconfirmed lab values of the active person. */
function useUnverifiedCount() {
  const { personId } = useActivePerson()
  const stats = useQuery({
    queryKey: labKeys.stats(personId ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/labs/stats', { params: { query: { person_id: personId! } } })),
    enabled: personId !== null,
    staleTime: 60_000,
  })
  const count = stats.data?.unverified ?? 0
  return count > 0 ? { count, alert: true } : null
}

export default defineModule({
  id: 'labs',
  nav: [{ id: 'labs', to: '/labs', label: 'labs:nav.title', icon: 'flask', group: 'measurements', order: 10, useCount: useUnverifiedCount }],
  areaNav: { path: '/labs', persistent: true, label: 'labs:nav.title', component: LabNav },
  routes: [
    { path: 'labs', lazy: () => import('./LabsPage').then((m) => ({ Component: m.default })) },
    { path: 'labs/compare', lazy: () => import('./ComparePage').then((m) => ({ Component: m.default })) },
    { path: 'labs/import', lazy: () => import('./ImportPage').then((m) => ({ Component: m.default })) },
    { path: 'labs/new', lazy: () => import('./EntryPage').then((m) => ({ Component: m.default })) },
    { path: 'labs/derived/:markerId', lazy: () => import('./DerivedTrendPage').then((m) => ({ Component: m.default })) },
    { path: 'labs/:code', lazy: () => import('./TrendPage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [{ id: 'labs-entry', label: 'labs:quick.entry', description: 'labs:quick.entryHint', icon: 'flask', order: 40, to: '/labs/new' }],
  captureReviewers: [{ kind: 'labs.lab_report', component: LabReportReviewer }],
  dashboardWidgets: [{ id: 'labs-latest', label: 'labs:widget.title', order: 20, component: LatestLabsWidget }],
  settingsPanels: [{ id: 'labs', label: 'labs:settings.title', order: 30, component: LabSettings }],
})
