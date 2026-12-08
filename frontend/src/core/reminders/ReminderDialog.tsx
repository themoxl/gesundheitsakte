/** Create / edit a manual reminder (title, due date, details, repeat rule). */
import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap } from '@/core/api'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, DateInput, Dialog, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import { useReminderInvalidate } from './ReminderActions'
import { dateToIso, isoToDate, REPEAT_OPTIONS, reminderError, repeatIdOf, type Reminder } from './api'

function defaultDue(): string {
  const date = new Date()
  date.setDate(date.getDate() + 7)
  return isoToDate(date.toISOString())
}

export interface ReminderDialogProps {
  open: boolean
  onClose: () => void
  /** Edit this manual reminder; omitted = create */
  reminder?: Reminder | null
  defaultPersonId?: string | null
  onSaved?: (reminder: Reminder) => void
}

export function ReminderDialog({ open, onClose, reminder, defaultPersonId, onSaved }: ReminderDialogProps) {
  if (!open) return null
  return <ReminderForm key={reminder?.id ?? 'new'} onClose={onClose} reminder={reminder ?? null} defaultPersonId={defaultPersonId ?? null} onSaved={onSaved} />
}

function ReminderForm({
  onClose,
  reminder,
  defaultPersonId,
  onSaved,
}: {
  onClose: () => void
  reminder: Reminder | null
  defaultPersonId: string | null
  onSaved?: (reminder: Reminder) => void
}) {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const invalidate = useReminderInvalidate()
  const { persons } = useActivePerson()
  const writable = persons.filter((p) => p.canWrite)
  const [personId, setPersonId] = useState(
    reminder?.personId ?? (writable.some((p) => p.id === defaultPersonId) ? defaultPersonId! : (writable[0]?.id ?? '')),
  )
  const [title, setTitle] = useState(reminder?.title ?? '')
  const [due, setDue] = useState<string | null>(reminder ? isoToDate(reminder.dueAt) : defaultDue())
  const [details, setDetails] = useState(reminder?.details ?? '')
  const initialRepeat = repeatIdOf(reminder?.rrule)
  const [repeat, setRepeat] = useState<string>(initialRepeat)
  const person = persons.find((p) => p.id === personId)

  const save = useMutation({
    mutationFn: async () => {
      const rrule =
        repeat === 'custom' ? (reminder?.rrule ?? null) : (REPEAT_OPTIONS.find((o) => o.id === repeat)?.rrule ?? null)
      const body = {
        title: title.trim(),
        dueAt: dateToIso(due!),
        details: details.trim() || null,
        rrule,
      }
      if (reminder) {
        return unwrap(api.PATCH('/api/v1/reminders/{reminder_id}', { params: { path: { reminder_id: reminder.id } }, body }))
      }
      return unwrap(api.POST('/api/v1/reminders', { body: { ...body, personId } }))
    },
    onSuccess: async (saved) => {
      toast(reminder ? t('toast.saved') : t('toast.created'))
      await invalidate()
      onSaved?.(saved)
      onClose()
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (title.trim() && due && personId) save.mutate()
  }
  const repeatOptions = [
    ...REPEAT_OPTIONS.map((o) => ({ value: o.id, label: t(`repeat.${o.id}`) })),
    ...(initialRepeat === 'custom' ? [{ value: 'custom', label: t('repeat.custom', { rule: reminder?.rrule ?? '' }) }] : []),
  ]

  return (
    <Dialog
      open
      title={reminder ? t('dialog.editTitle') : t('dialog.createTitle')}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button type="submit" form="rem-form" variant="primary" busy={save.isPending} disabled={!title.trim() || !due || !personId}>
            {t('common:actions.save')}
          </Button>
        </>
      }
    >
      <form id="rem-form" className="rem-stack" onSubmit={submit}>
        {reminder ? (
          person && <PersonBadge name={person.displayName} color={person.color} />
        ) : (
          <Field label={t('dialog.person')}>
            <Select value={personId} onChange={(e) => setPersonId(e.target.value)} options={writable.map((p) => ({ value: p.id, label: p.displayName }))} />
          </Field>
        )}
        {!reminder && person && <PersonBadge name={person.displayName} color={person.color} />}
        <Field label={t('fields.title')}>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} required autoFocus />
        </Field>
        <Field label={t('dialog.due')}>
          <DateInput value={due} onValueChange={setDue} required />
        </Field>
        <Field label={t('dialog.repeat')} hint={t('dialog.repeatHint')}>
          <Select value={repeat} onChange={(e) => setRepeat(e.target.value)} options={repeatOptions} />
        </Field>
        <Field label={t('dialog.details')}>
          <Textarea value={details} onChange={(e) => setDetails(e.target.value)} rows={3} maxLength={4000} />
        </Field>
        {save.error && <p className="field-error">{reminderError(save.error, t)}</p>}
      </form>
    </Dialog>
  )
}
