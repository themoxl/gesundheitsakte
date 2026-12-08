/** Start page widget "Fällig": overdue and soon-due reminders of the active person (or the family). */
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { useActivePerson } from '@/core/persons/PersonProvider'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { Badge, IconButton, LoadingLine, PersonBadge } from '@/core/ui'
import { useReminderStatus } from './ReminderActions'
import { inDays, isOverdue, itemsOf, reminderKeys, useReminderCounts, type Reminder } from './api'
import './reminders.css'

export default function DueWidget({ personId }: DashboardWidgetProps) {
  const { t } = useTranslation('reminders')
  const { persons } = useActivePerson()
  const counts = useReminderCounts(personId)
  const days = counts.data?.dueSoonDays ?? 14
  const due = useQuery({
    queryKey: [...reminderKeys.due(personId), days],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/reminders', {
          params: { query: { person_id: personId ?? undefined, view: 'open', due_before: inDays(days), limit: 8 } },
        }),
      ),
  })
  const status = useReminderStatus()
  const rows = useMemo(() => itemsOf<Reminder>(due.data), [due.data])
  const showPerson = personId === null && persons.length > 1

  if (due.isPending) return <LoadingLine label={t('common:state.loading')} />
  return (
    <div>
      {rows.length === 0 ? (
        <p className="muted small">{t('widget.empty', { days })}</p>
      ) : (
        <ul className="list-plain rem-widget-list">
          {rows.map((reminder) => {
            const person = persons.find((p) => p.id === reminder.personId)
            return (
              <li key={reminder.id}>
                <Link className="grow" to={`/reminders?reminder=${reminder.id}`}>
                  {reminder.title}
                </Link>
                {showPerson && person && <PersonBadge name={person.displayName} color={person.color} />}
                {isOverdue(reminder) ? (
                  <Badge tone="warn">{t('overdueSince', { date: formatDate(reminder.dueAt) })}</Badge>
                ) : (
                  <Badge tone="neutral">{formatDate(reminder.dueAt)}</Badge>
                )}
                {person?.canWrite && (
                  <IconButton
                    icon="check"
                    label={`${t('widget.done')}: ${reminder.title}`}
                    disabled={status.isPending}
                    onClick={() => status.mutate({ reminder, status: 'done' })}
                  />
                )}
              </li>
            )
          })}
        </ul>
      )}
      <div className="rem-widget-foot">
        <Link className="text-btn" to="/reminders">
          {t('widget.all')}
        </Link>
      </div>
    </div>
  )
}
