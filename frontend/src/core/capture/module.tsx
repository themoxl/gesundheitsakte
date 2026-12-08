/**
 * Capture core area ("Erfassen und Prüfen"): review queue list + review screen. The nav count shows captures
 * waiting for review (accessible persons).
 */
import { useQuery } from '@tanstack/react-query'
import { defineModule } from '@/core/registry/types'
import { captureKeys, getCounts } from './api'

function useReviewCount(): { count: number; alert?: boolean } | null {
  const counts = useQuery({ queryKey: captureKeys.counts(null), queryFn: () => getCounts(null), staleTime: 30_000 })
  const count = typeof counts.data?.review === 'number' ? counts.data.review : 0
  return { count, alert: count > 0 }
}

export default defineModule({
  id: 'capture',
  nav: [
    { id: 'capture', to: '/capture', label: 'capture:nav.title', icon: 'clipboard', group: 'overview', order: 20, useCount: useReviewCount },
  ],
  routes: [
    { path: 'capture', lazy: () => import('./CaptureListPage').then((m) => ({ Component: m.default })) },
    { path: 'capture/:captureId', lazy: () => import('./CaptureReviewPage').then((m) => ({ Component: m.default })) },
  ],
})
