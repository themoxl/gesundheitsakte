import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, formatDateTime } from '@/core/format'
import { Button, DateInput, Field, Icon } from '@/core/ui'
import { journalCreateLink, journalEventLink, orderedDays, type JournalEvent } from './journal'
import { inPeriod, isDay, type DatePeriod } from './model'

export interface DaySelection { first: string; last: string }

export function AnnotationControls({ selectedDay, period, selection, onSelection }: {
  selectedDay: string; period: DatePeriod; selection: DaySelection | null; onSelection: (range: DaySelection | null) => void
}) {
  const { t } = useTranslation('trends')
  const days = selection && orderedDays(selection.first, selection.last)
  const change = (key: keyof DaySelection, value: string | null) => {
    if (selection && isDay(value) && inPeriod(value, period)) onSelection({ ...selection, [key]: value })
  }
  return <section className="trends-annotation-tools stack" aria-label={t('journal.marking')}>
    <div className="row wrap">
      <Link className="btn small" to={journalCreateLink({ from: selectedDay, to: selectedDay })}><Icon name="plus" />{t('journal.createDay')}</Link>
      {!selection && <Button size="small" icon="calendar" onClick={() => onSelection({ first: selectedDay, last: selectedDay })}>{t('journal.markPeriod')}</Button>}
    </div>
    {!selection && <p className="small muted trends-annotation-hint">{t('journal.dayMarkHint')}</p>}
    {selection && days && <div className="trends-annotation-draft">
      <p className="small muted">{t('journal.markHint')}</p>
      <p className="small num" aria-live="polite">{formatDate(days.from)} – {formatDate(days.to)}</p>
      <div className="row wrap">
        <Field label={t('journal.from')}><DateInput value={selection.first} min={period.from} max={period.to} onValueChange={(value) => change('first', value)} /></Field>
        <Field label={t('journal.until')}><DateInput value={selection.last} min={period.from} max={period.to} onValueChange={(value) => change('last', value)} /></Field>
        <Link className="btn primary small" to={journalCreateLink(days)}><Icon name="plus" />{t('journal.createPeriod')}</Link>
        <Button size="small" variant="ghost" onClick={() => onSelection(null)}>{t('common:actions.cancel')}</Button>
      </div>
    </div>}
  </section>
}

function sourceKey(source: string): string {
  switch (source) {
    case 'manual': return 'manual'
    case 'import:apple-health': return 'apple'
    case 'import:health-connect': return 'healthConnect'
    case 'integration:home-assistant': return 'homeAssistant'
    default: return 'other'
  }
}

export function DayJournal({ events, failed }: { events: JournalEvent[]; failed: boolean }) {
  const { t } = useTranslation('trends')
  return <section className="trends-journal-day stack">
    <h4 className="eyebrow">{t('journal.dayEvents')}</h4>
    {failed ? <p className="muted small">{t('unavailable')}</p> : events.length === 0 ? <p className="muted small">{t('journal.noEvents')}</p> : <div className="trends-journal-list">
      {events.map((event) => <Link className="trends-exam trends-journal-entry" key={event.id} to={journalEventLink(event.id)} data-thea-ref={`journal_event:${event.id}`}>
        <Icon name="calendar" /><div>
          <strong>{event.title}</strong>
          <span className="muted small">{t(`journal.kinds.${event.kind}`)} · {t(`journal.sources.${sourceKey(event.source)}`)}</span>
          <span className="small">{formatDateTime(event.startAt)}{event.endAt && event.endAt !== event.startAt ? ` – ${formatDateTime(event.endAt)}` : ''}</span>
          {event.description && <span className="small trends-event-description">{event.description}</span>}
          {event.tags.length > 0 && <span className="muted small">{event.tags.join(' · ')}</span>}
          {event.documents.length > 0 && <span className="trends-doc-count muted small"><Icon name="document" />{t('journal.documents', { count: event.documents.length })}</span>}
        </div><Icon name="chevron-right" />
      </Link>)}
    </div>}
    <Link to="/journal">{t('journal.open')}</Link>
  </section>
}
