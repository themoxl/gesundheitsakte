/** Accessible annotation workflow and event list complement the markers on the vital chart. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime, formatNumber } from '@/core/format'
import { Button, Checkbox, Field, Icon } from '@/core/ui'
import { draftRange, journalCreateUrl, journalEventUrl, MAX_OVERLAY_EVENTS, type EventDraft, type JournalEvent } from './journal'

export function JournalControls({ showEvents, onShowEvents, canWrite, marking, onMarking, draft, onDraft, raw, hasOwnPoints }: {
  showEvents: boolean
  onShowEvents: (visible: boolean) => void
  canWrite: boolean
  marking: boolean
  onMarking: (marking: boolean) => void
  draft: EventDraft
  onDraft: (draft: EventDraft) => void
  raw: boolean
  hasOwnPoints: boolean
}) {
  const { t } = useTranslation('vitals')
  const range = draftRange(draft)
  return (
    <div className="vit-journal-controls">
      <div className="vit-journal-toolbar">
        <Checkbox label={t('journal.showEvents')} checked={showEvents} onChange={(e) => onShowEvents(e.target.checked)} />
        {canWrite && <Button size="small" icon="plus" aria-expanded={marking} onClick={() => onMarking(!marking)}>{t('journal.mark')}</Button>}
        <Link to="/journal" className="small">{t('journal.open')}</Link>
      </div>
      {canWrite && marking && (
        <section className="vit-journal-draft" aria-label={t('journal.mark')}>
          <p className="small muted" aria-live="polite">{t(raw && hasOwnPoints ? 'journal.markRawHint' : 'journal.markManualHint')}</p>
          <div className="field-row">
            <Field label={t('journal.start')}>
              <input className="input" type="datetime-local" step="0.001" value={draft.start} onChange={(e) => onDraft({ ...draft, start: e.target.value, startExact: undefined })} required />
            </Field>
            <Field label={t('journal.end')}>
              <input className="input" type="datetime-local" step="0.001" value={draft.end} onChange={(e) => onDraft({ ...draft, end: e.target.value, endExact: undefined })} />
            </Field>
          </div>
          {draft.start && draft.end && !range && <p className="field-error small" role="alert">{t('journal.invalidRange')}</p>}
          <div className="row wrap">
            {range ? <Link className="btn primary small" to={journalCreateUrl(range)}>{t('journal.continue')}</Link> : <Button size="small" variant="primary" disabled>{t('journal.continue')}</Button>}
            <Button size="small" variant="ghost" onClick={() => onMarking(false)}>{t('common:actions.cancel')}</Button>
          </div>
        </section>
      )}
    </div>
  )
}

function eventTime(event: JournalEvent): string {
  const time = formatDateTime(event.startAt)
  return event.endAt && Date.parse(event.endAt) > Date.parse(event.startAt) ? `${time} – ${formatDateTime(event.endAt)}` : time
}

const sourceKey = (source: string) => source === 'manual' ? 'manual' : source === 'import:apple-health' ? 'appleHealth' : source === 'import:health-connect' ? 'healthConnect' : source === 'integration:home-assistant' ? 'homeAssistant' : 'other'

/** Text list is always navigable, even on touch devices or if markers overlap. */
export function JournalEventList({ events, total, pending, error, onRetry, showEvents, personName }: {
  events: JournalEvent[]
  total: number
  pending: boolean
  error: boolean
  onRetry: () => void
  showEvents: boolean
  personName: string
}) {
  const { t } = useTranslation('vitals')
  const [shown, setShown] = useState(8)
  return (
    <section className="vit-journal-events" aria-label={t('journal.list')}>
      <div className="vit-journal-event-head">
        <h3 className="vit-journal-heading">{t('journal.list')}</h3>
        <span className="tiny muted">{personName} · {t('journal.count', { count: total })}</span>
      </div>
      <p className="tiny muted">{t('journal.contextHint')}{showEvents && events.length > 0 && ` ${t('journal.markerHint')}`}</p>
      {pending ? <p className="tiny muted">{t('common:state.loading')}</p> : error ? (
        <div className="row wrap"><p className="small muted" role="status">{t('journal.loadError')}</p><Button size="small" onClick={onRetry}>{t('journal.retry')}</Button></div>
      ) : events.length ? (
        <>
          {showEvents && events.length > MAX_OVERLAY_EVENTS && <p className="tiny muted">{t('journal.markerLimit', { count: MAX_OVERLAY_EVENTS })}</p>}
          <ul className="vit-journal-list list-plain">
            {events.slice(0, shown).map((event) => (
              <li key={event.id}>
                <Link to={journalEventUrl(event.id)} className="vit-journal-link">
                  <i className={`vit-event-key ${event.endAt && Date.parse(event.endAt) > Date.parse(event.startAt) ? 'vit-event-area' : 'vit-event-point'}`} aria-hidden="true" />
                  <span className="vit-journal-event-copy">
                    <strong>{event.title}</strong>
                    <span className="tiny muted">{t(`journal:kinds.${event.kind}`, { defaultValue: t('journal:kinds.other') })} · {eventTime(event)}</span>
                  </span>
                  <span className="tiny muted vit-journal-source">{t(`journal.source.${sourceKey(event.source)}`)}</span>
                  <Icon name="chevron-right" className="muted" />
                </Link>
              </li>
            ))}
          </ul>
          {shown < events.length && <Button size="small" onClick={() => setShown(shown + 12)}>{t('journal.more', { count: Math.min(12, events.length - shown) })}</Button>}
          {total > events.length && <p className="small muted">{t('journal.listLimit', { shown: formatNumber(events.length), total: formatNumber(total) })} <Link to="/journal">{t('journal.open')}</Link></p>}
        </>
      ) : <p className="small muted">{t('journal.empty')}</p>}
    </section>
  )
}
