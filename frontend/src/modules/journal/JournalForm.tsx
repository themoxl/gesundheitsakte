import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { parseTags } from '@/core/notes/model'
import { Button, Checkbox, DateInput, Dialog, Field, Input, Select, Textarea } from '@/core/ui'
import { createEvent, invalidateJournal, KINDS, updateEvent, type JournalEvent, type JournalKind } from './api'
import { parseDateTime, toLocalInput } from './time'

/** A selected observation can be in either occurrence of an ambiguous local DST time. */
const exactTimestamp = (value: string | null | undefined) => value && /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) && parseDateTime(value) ? value : null

export function JournalForm({ personId, event, prefillStart, prefillEnd, prefillDate, onClose, onSaved }: {
  personId: string; event?: JournalEvent; prefillStart?: string | null; prefillEnd?: string | null; prefillDate?: string | null;
  onClose: () => void; onSaved: (event: JournalEvent) => void
}) {
  const { t } = useTranslation('journal')
  const client = useQueryClient()
  const id = useId()
  const locked = Boolean(event && event.source !== 'manual')
  const [dateOnly, setDateOnly] = useState(!event && !prefillStart && Boolean(prefillDate && /^\d{4}-\d{2}-\d{2}$/.test(prefillDate) && parseDateTime(prefillDate)))
  const [draftDate, setDraftDate] = useState(prefillDate ?? '')
  const [draftTime, setDraftTime] = useState('')
  const [kind, setKind] = useState<JournalKind>(event?.kind ?? 'observation')
  const [title, setTitle] = useState(event?.title ?? '')
  const [startAt, setStartAt] = useState(() => {
    const supplied = event?.startAt ?? prefillStart
    return supplied && parseDateTime(supplied) ? toLocalInput(supplied) : toLocalInput().slice(0, 16)
  })
  const [endAt, setEndAt] = useState(() => {
    const supplied = event?.endAt ?? prefillEnd
    return supplied && parseDateTime(supplied) ? toLocalInput(supplied) : ''
  })
  const [startExact, setStartExact] = useState(() => exactTimestamp(event?.startAt ?? prefillStart))
  const [endExact, setEndExact] = useState(() => exactTimestamp(event?.endAt ?? prefillEnd))
  const [hasEnd, setHasEnd] = useState(Boolean(endAt))
  const [description, setDescription] = useState(event?.description ?? '')
  const [tagInput, setTagInput] = useState((event?.tags ?? []).join(', '))
  const parsedTags = parseTags(tagInput)
  const start = parseDateTime(dateOnly ? draftDate && draftTime ? `${draftDate}T${draftTime}` : '' : startExact ?? startAt)
  const end = hasEnd ? parseDateTime(endExact ?? endAt) : null
  const timeInvalid = !locked && (!start || (hasEnd && (!end || end <= start)))
  const mutation = useMutation({
    mutationFn: () => {
      const body = { title: title.trim(), description: description.trim() || null, tags: parsedTags.tags }
      if (event && locked) return updateEvent(event.id, body)
      const full = { ...body, kind, startAt: (!dateOnly && startExact) || start!.toISOString(), endAt: hasEnd ? endExact ?? end!.toISOString() : null }
      return event ? updateEvent(event.id, full) : createEvent({ personId, ...full })
    },
    onSuccess: async (saved) => {
      client.setQueryData(['journal', 'event', personId, saved.id], saved)
      await invalidateJournal(client)
      onSaved(saved)
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!title.trim() || timeInvalid || parsedTags.error || mutation.isPending) return
    mutation.mutate()
  }
  return (
    <Dialog open title={t(event ? 'actions.edit' : 'actions.new')} width={540} onClose={() => { if (!mutation.isPending) onClose() }}
      footer={<><Button variant="ghost" onClick={onClose} disabled={mutation.isPending}>{t('common:actions.cancel')}</Button><Button form={id} type="submit" variant="primary" busy={mutation.isPending} disabled={!title.trim() || timeInvalid || Boolean(parsedTags.error)}>{t('common:actions.save')}</Button></>}>
      <form className="stack journal-form" id={id} onSubmit={submit}>
        {locked && <p className="note-strip small"><strong>{t('fields.importLocked')}</strong></p>}
        <Field label={t('fields.kind')}>
          <Select value={kind} onChange={(e) => setKind(e.target.value as JournalKind)} options={KINDS.map((value) => ({ value, label: t(`kinds.${value}`) }))} disabled={locked || mutation.isPending} />
        </Field>
        <Field label={t('fields.title')}>
          <Input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required placeholder={t('fields.titlePlaceholder')} disabled={mutation.isPending} />
        </Field>
        {dateOnly ? <div className="stack">
          <p className="note-strip small">{t('fields.dateOnlyHint')}</p>
          <div className="journal-date-time">
            <Field label={t('fields.date')}><DateInput value={draftDate} onValueChange={(date) => setDraftDate(date ?? '')} disabled={mutation.isPending} required /></Field>
            <Field label={t('fields.time')}><Input type="time" step="any" value={draftTime} onChange={(e) => setDraftTime(e.target.value)} disabled={mutation.isPending} required /></Field>
          </div>
          <Button size="small" icon="calendar" variant="ghost" disabled={!parseDateTime(draftDate) || mutation.isPending} onClick={() => {
            const first = parseDateTime(draftDate)!
            const last = new Date(first)
            last.setDate(last.getDate() + 1)
            setStartAt(toLocalInput(first)); setEndAt(toLocalInput(last)); setStartExact(first.toISOString()); setEndExact(last.toISOString()); setHasEnd(true); setDateOnly(false)
          }}>{t('fields.wholeDay')}</Button>
        </div> : <Field label={t('fields.start')} hint={t('fields.localTime')}>
          <Input type="datetime-local" step="any" value={startAt} onChange={(e) => { setStartAt(e.target.value); setStartExact(null) }} required disabled={locked || mutation.isPending} />
        </Field>}
        <Checkbox label={t('fields.hasEnd')} checked={hasEnd} disabled={locked || mutation.isPending} onChange={(e) => {
          setHasEnd(e.target.checked)
          if (e.target.checked && !endAt && start) {
            const suggested = new Date(start.getTime() + 30 * 60 * 1000)
            setEndAt(toLocalInput(suggested)); setEndExact(suggested.toISOString())
          }
        }} />
        {hasEnd && <Field label={t('fields.end')} error={!locked && end && start && end <= start ? t('errors.timeOrder') : undefined}>
          <Input type="datetime-local" step="any" value={endAt} onChange={(e) => { setEndAt(e.target.value); setEndExact(null) }} disabled={locked || mutation.isPending} required />
        </Field>}
        <Field label={t('fields.description')}>
          <Textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={20000} rows={4} disabled={mutation.isPending} placeholder={t('fields.descriptionPlaceholder')} />
        </Field>
        <Field label={t('fields.tags')} hint={t('fields.tagsHint')} error={parsedTags.error ? t(`notes:tagErrors.${parsedTags.error}`) : undefined}>
          <Input value={tagInput} onChange={(e) => setTagInput(e.target.value)} disabled={mutation.isPending} />
        </Field>
        {mutation.error && <p role="alert" className="field-error">{errorMessage(mutation.error, t)}</p>}
      </form>
    </Dialog>
  )
}
