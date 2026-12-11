/**
 * Area navigation of the body page for the module contract (`module.ts`). The index itself needs the figure's
 * catalogue mapping, so it is loaded with the page and not with the app.
 */
import { lazy, Suspense } from 'react'

const BodyAreaNav = lazy(() => import('./BodyIndex'))

export function BodyNav({ onNavigate }: { onNavigate: () => void }) {
  return (
    <Suspense fallback={null}>
      <BodyAreaNav onNavigate={onNavigate} />
    </Suspense>
  )
}
