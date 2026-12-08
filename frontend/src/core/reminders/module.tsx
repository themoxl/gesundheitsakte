/**
 * Reminders area: page `/reminders`, nav badge (overdue count of the active person), start page widget
 * "Fällig", settings panels "Kalender-Abo" (everyone) and "Benachrichtigungen" (admins).
 * Widget and panels load lazily so the eager registry stays small.
 */
import { lazy, Suspense, type ComponentType } from 'react'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { defineModule, type DashboardWidgetProps } from '@/core/registry/types'
import { LoadingLine } from '@/core/ui'
import { useReminderCounts } from './api'

function lazyPanel<P extends object>(load: () => Promise<{ default: ComponentType<P> }>): ComponentType<P> {
  const Inner = lazy(load)
  return function LazyPanel(props: P) {
    return (
      <Suspense fallback={<LoadingLine label="…" />}>
        <Inner {...props} />
      </Suspense>
    )
  }
}

/** Nav badge: overdue reminders of the active person (alert style, counts only). Never throws. */
function useOverdueCount() {
  const { personId } = useActivePerson()
  const counts = useReminderCounts(personId)
  const overdue = counts.data?.overdue ?? 0
  return overdue > 0 ? { count: overdue, alert: true } : null
}

const DueWidget = lazyPanel<DashboardWidgetProps>(() => import('./DueWidget'))
const CalendarSettings = lazyPanel(() => import('./CalendarSettings'))
const NotifySettings = lazyPanel(() => import('./NotifySettings'))

export default defineModule({
  id: 'reminders',
  nav: [
    {
      id: 'reminders',
      to: '/reminders',
      label: 'reminders:nav.title',
      icon: 'bell',
      group: 'overview',
      order: 20,
      useCount: useOverdueCount,
    },
  ],
  routes: [{ path: 'reminders', lazy: () => import('./RemindersPage').then((m) => ({ Component: m.default })) }],
  dashboardWidgets: [{ id: 'reminders-due', label: 'reminders:widget.title', order: 5, component: DueWidget }],
  settingsPanels: [
    { id: 'reminders-calendar', label: 'reminders:settings.calendarTab', order: 40, component: CalendarSettings },
    { id: 'reminders-notify', label: 'reminders:settings.notifyTab', order: 41, adminOnly: true, component: NotifySettings },
  ],
})
