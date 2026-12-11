/** The exam may only have a date; show overlapping journal entries, never assume its clock time. */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Icon, LoadingLine, Panel } from '@/core/ui'
import type { EcgExam } from './api'

export function JournalContext({ exam, canWrite }: { exam: EcgExam; canWrite: boolean }) {
  const { t } = useTranslation('ecg')
  const start = new Date(`${exam.performedOn}T00:00:00`)
  const end = new Date(start)
  end.setDate(end.getDate() + 1)
  const from = start.toISOString()
  const until = end.toISOString()
  const events = useQuery({
    queryKey: ['journal', 'ecg-day', exam.personId, from, until],
    queryFn: () => unwrap(api.GET('/api/v1/journal/events', { params: { query: { person_id: exam.personId, start: from, end: until, limit: 5000 } } })),
  })
  const rows = (events.data?.items ?? []).filter((item) => item.personId === exam.personId)
  return <Panel title={t('journal.title')} actions={<Link className="btn ghost small" to={`/journal?date=${exam.performedOn}`}><Icon name="calendar" />{t('journal.open')}</Link>}>
    <p className="muted small">{t('journal.hint')}</p>
    {events.isPending ? <LoadingLine label={t('common:state.loading')} /> : events.isError ? <p className="field-error">{errorMessage(events.error, t)}</p> : rows.length ? (
      <ul className="ecg-journal-list">
        {rows.map((entry) => <li key={entry.id}>
          <Link className="ecg-journal-event" to={`/journal?event=${entry.id}`}>
            <div className="row wrap"><Badge tone="neutral">{t(`journal:kinds.${entry.kind}`, { defaultValue: entry.kind })}</Badge><strong>{entry.title}</strong></div>
            <span className="muted small">{formatDateTime(entry.startAt)}{entry.endAt ? ` – ${formatDateTime(entry.endAt)}` : ''}</span>
          </Link>
        </li>)}
      </ul>
    ) : <p className="muted small">{t('journal.empty')}</p>}
    {canWrite && <Link className="btn small" to={`/journal?new=1&date=${exam.performedOn}`}><Icon name="plus" />{t('journal.add')}</Link>}
  </Panel>
}
