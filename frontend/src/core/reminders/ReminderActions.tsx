/** Shared reminder actions: status mutation (done / snooze / dismiss / reopen) and the snooze menu. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap } from '@/core/api'
import { formatDate, todayIso } from '@/core/format'
import { Button, cx, DateInput, Popover, useToast } from '@/core/ui'
import { dateToIso, reminderError, snoozeUntil, type Reminder, type ReminderStatus, type SnoozePreset } from './api'

export interface StatusChange {
  reminder: Pick<Reminder, 'id'>
  status: ReminderStatus
  snoozedUntil?: string | null
}

export function useReminderInvalidate() {
  const queryClient = useQueryClient()
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ['reminders'] })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
}

/** POST /api/v1/reminders/{id}/status with a toast per outcome. */
export function useReminderStatus() {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const invalidate = useReminderInvalidate()
  return useMutation({
    mutationFn: ({ reminder, status, snoozedUntil }: StatusChange) =>
      unwrap(
        api.POST('/api/v1/reminders/{reminder_id}/status', {
          params: { path: { reminder_id: reminder.id } },
          body: { status, snoozedUntil: status === 'snoozed' ? (snoozedUntil ?? null) : null },
        }),
      ),
    onSuccess: async (result, change) => {
      if (change.status === 'done') {
        toast(result?.next ? t('toast.next', { date: formatDate(result.next.dueAt) }) : t('toast.done'))
      } else if (change.status === 'snoozed') {
        toast(t('toast.snoozed', { date: formatDate(change.snoozedUntil ?? null) }))
      } else if (change.status === 'dismissed') {
        toast(t('toast.dismissed'))
      } else {
        toast(t('toast.reopened'))
      }
      await invalidate()
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
}

/** "Verschieben" button with presets (tomorrow / week / month) and a free date (always in the future). */
export function SnoozeMenu({
  onSnooze,
  busy,
  size = 'small',
}: {
  onSnooze: (snoozedUntil: string) => void
  busy?: boolean
  size?: 'small' | 'normal'
}) {
  const { t } = useTranslation('reminders')
  const anchor = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [day, setDay] = useState<string | null>(null)
  const choose = (value: string) => {
    setOpen(false)
    onSnooze(value)
  }
  const presets: SnoozePreset[] = ['tomorrow', 'week', 'month']
  const minDay = (() => {
    const tomorrow = new Date()
    tomorrow.setDate(tomorrow.getDate() + 1)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${tomorrow.getFullYear()}-${pad(tomorrow.getMonth() + 1)}-${pad(tomorrow.getDate())}`
  })()
  return (
    <>
      <button
        ref={anchor}
        type="button"
        className={cx('btn', 'ghost', size === 'small' && 'small')}
        disabled={busy}
        aria-busy={busy || undefined}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={(event) => {
          event.stopPropagation()
          setOpen((v) => !v)
        }}
      >
        {busy && <span className="spinner" aria-hidden="true" />}
        {t('actions.snooze')}
      </button>
      <Popover anchor={anchor} open={open} onClose={() => setOpen(false)} role="dialog" label={t('snooze.title')}>
        <div className="rem-snooze" onClick={(event) => event.stopPropagation()}>
          <span className="rem-snooze-title">{t('snooze.title')}</span>
          {presets.map((preset) => (
            <Button key={preset} size="small" variant="ghost" onClick={() => choose(snoozeUntil(preset))}>
              {t(`snooze.${preset}`)}
            </Button>
          ))}
          <div className="rem-snooze-date">
            <DateInput aria-label={t('snooze.date')} value={day} min={minDay} onValueChange={setDay} />
            <Button size="small" disabled={!day || day <= todayIso()} onClick={() => day && choose(dateToIso(day, 8))}>
              {t('snooze.apply')}
            </Button>
          </div>
        </div>
      </Popover>
    </>
  )
}
