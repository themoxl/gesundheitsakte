/**
 * Reminders (docs/design.md §3 "Liste + Detail"): status chips with counts (Offen · Bald fällig · Überfällig ·
 * Verschoben · Erledigt · Verworfen), active person or all persons, table with row actions, details + notes
 * on the right. Manual reminders can be created, edited and deleted; generated ones follow their module.
 */
import { useMutation, useQuery } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate, formatDateTime } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, KeyValue, LoadingLine, PersonBadge, StatusChip, Table, useToast } from '@/core/ui'
import { ReminderDialog } from './ReminderDialog'
import { SnoozeMenu, useReminderInvalidate, useReminderStatus } from './ReminderActions'
import {
  countFor,
  isOverdue,
  itemsOf,
  reminderError,
  reminderKeys,
  repeatIdOf,
  useReminderCounts,
  VIEWS,
  type Reminder,
  type ReminderView,
} from './api'
import './reminders.css'

const CHIP_TONE: Partial<Record<ReminderView, 'warn' | 'accent' | 'neutral' | 'ok' | 'info'>> = {
  overdue: 'warn',
  due_soon: 'accent',
  done: 'ok',
}

export function sourceLabel(t: TFunction, module: string): string {
  return t(`reminders:sources.${module}`, { defaultValue: module })
}

function DueCell({ reminder }: { reminder: Reminder }) {
  const { t } = useTranslation('reminders')
  return (
    <span className="rem-due">
      {formatDate(reminder.dueAt)}
      {isOverdue(reminder) && <Badge tone="warn">{t('overdue')}</Badge>}
      {reminder.status === 'snoozed' && reminder.snoozedUntil && (
        <Badge tone="neutral">{t('snoozedTo', { date: formatDate(reminder.snoozedUntil) })}</Badge>
      )}
    </span>
  )
}

function RowActions({ reminder, canWrite, compact = false }: { reminder: Reminder; canWrite: boolean; compact?: boolean }) {
  const { t } = useTranslation('reminders')
  const status = useReminderStatus()
  if (!canWrite) return null
  const busy = status.isPending && status.variables?.reminder.id === reminder.id
  const stop = (event: React.MouseEvent) => event.stopPropagation()
  if (reminder.status !== 'open') {
    return (
      <div className="rem-actions" onClick={stop}>
        <Button size="small" variant="ghost" busy={busy} onClick={() => status.mutate({ reminder, status: 'open' })}>
          {t('actions.reopen')}
        </Button>
      </div>
    )
  }
  return (
    <div className="rem-actions" onClick={stop}>
      <Button size="small" icon="check" busy={busy && status.variables?.status === 'done'} onClick={() => status.mutate({ reminder, status: 'done' })}>
        {t('actions.done')}
      </Button>
      <SnoozeMenu onSnooze={(snoozedUntil) => status.mutate({ reminder, status: 'snoozed', snoozedUntil })} />
      {!compact && (
        <Button size="small" variant="ghost" onClick={() => status.mutate({ reminder, status: 'dismissed' })}>
          {t('actions.dismiss')}
        </Button>
      )}
    </div>
  )
}

function ReminderDetails({
  reminder,
  person,
  canWrite,
  onEdit,
  onDeleted,
}: {
  reminder: Reminder
  person: Person | undefined
  canWrite: boolean
  onEdit: () => void
  onDeleted: () => void
}) {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const invalidate = useReminderInvalidate()
  const status = useReminderStatus()
  const [confirm, setConfirm] = useState(false)
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/reminders/{reminder_id}', { params: { path: { reminder_id: reminder.id } } })),
    onSuccess: async () => {
      setConfirm(false)
      toast(t('toast.deleted'))
      await invalidate()
      onDeleted()
    },
  })
  const manual = reminder.origin === 'manual'
  const repeat = repeatIdOf(reminder.rrule)
  return (
    <div className="stack">
      <h3>{reminder.title}</h3>
      <div className="row wrap">
        {person && <PersonBadge name={person.displayName} color={person.color} />}
        <Badge tone={reminder.status === 'done' ? 'ok' : 'neutral'}>{t(`status.${reminder.status}`)}</Badge>
        {isOverdue(reminder) && <Badge tone="warn">{t('overdueSince', { date: formatDate(reminder.dueAt) })}</Badge>}
      </div>
      <KeyValue
        items={[
          [t('fields.due'), formatDate(reminder.dueAt)],
          ...(reminder.snoozedUntil ? [[t('fields.snoozedUntil'), formatDate(reminder.snoozedUntil)] as [string, string]] : []),
          ...(reminder.doneAt ? [[t('fields.doneAt'), formatDateTime(reminder.doneAt)] as [string, string]] : []),
          [t('fields.source'), sourceLabel(t, reminder.sourceModule)],
          [t('fields.origin'), t(`origin.${reminder.origin}`, { defaultValue: reminder.origin })],
          [t('fields.repeat'), repeat === 'custom' ? t('repeat.custom', { rule: reminder.rrule }) : t(`repeat.${repeat}`)],
          ...(reminder.targetType && reminder.targetId
            ? [[t('fields.target'), <span className="mono">{`${reminder.targetType} · ${reminder.targetId.slice(0, 12)}`}</span>] as [string, React.ReactNode]]
            : []),
          [t('fields.created'), formatDateTime(reminder.createdAt)],
        ]}
      />
      {reminder.details && <p className="doc-text">{reminder.details}</p>}
      {!manual && <p className="rem-hint">{t('generatedHint', { source: sourceLabel(t, reminder.sourceModule) })}</p>}
      {canWrite && (
        <div className="rem-detail-actions">
          {reminder.status === 'open' ? (
            <>
              <Button variant="primary" icon="check" busy={status.isPending && status.variables?.status === 'done'} onClick={() => status.mutate({ reminder, status: 'done' })}>
                {t('actions.done')}
              </Button>
              <SnoozeMenu size="normal" onSnooze={(snoozedUntil) => status.mutate({ reminder, status: 'snoozed', snoozedUntil })} />
              <Button variant="ghost" onClick={() => status.mutate({ reminder, status: 'dismissed' })}>
                {t('actions.dismiss')}
              </Button>
            </>
          ) : (
            <Button onClick={() => status.mutate({ reminder, status: 'open' })}>{t('actions.reopen')}</Button>
          )}
        </div>
      )}
      {canWrite && manual && (
        <div className="rem-detail-actions">
          <Button size="small" icon="pencil" onClick={onEdit}>
            {t('actions.edit')}
          </Button>
          <span className="spacer" />
          <Button size="small" variant="danger" icon="trash" onClick={() => setConfirm(true)}>
            {t('actions.delete')}
          </Button>
        </div>
      )}
      <Dialog
        open={confirm}
        title={t('delete.title')}
        onClose={() => setConfirm(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('delete.confirm')}
            </Button>
          </>
        }
      >
        <p>{t('delete.text', { title: reminder.title })}</p>
        {remove.error && <p className="field-error">{reminderError(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export default function RemindersPage() {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const invalidate = useReminderInvalidate()
  const { person, personId, persons } = useActivePerson()
  const [params, setParams] = useSearchParams()
  const [view, setView] = useState<ReminderView>('open')
  const [family, setFamily] = useState(false)
  const [dialog, setDialog] = useState<{ open: boolean; edit: Reminder | null }>({ open: false, edit: null })
  const selectedId = params.get('reminder')
  const scopeId = family || !personId ? null : personId

  const counts = useReminderCounts(scopeId)
  const list = useQuery({
    queryKey: reminderKeys.list(scopeId, view),
    queryFn: () => unwrap(api.GET('/api/v1/reminders', { params: { query: { person_id: scopeId ?? undefined, view, limit: 500 } } })),
  })
  const rows = useMemo(() => itemsOf<Reminder>(list.data), [list.data])
  const fromList = rows.find((r) => r.id === selectedId)
  const detail = useQuery({
    queryKey: reminderKeys.detail(selectedId ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/reminders/{reminder_id}', { params: { path: { reminder_id: selectedId! } } })),
    enabled: Boolean(selectedId) && !fromList,
  })
  const selected = fromList ?? (detail.data && 'id' in detail.data ? detail.data : null)
  const selectedPerson = persons.find((p) => p.id === selected?.personId)
  const canWriteSelected = selectedPerson?.canWrite ?? false
  const anyWritable = persons.some((p) => p.canWrite)
  const showPerson = scopeId === null && persons.length > 1

  useEffect(() => {
    if (!personId) setFamily(true)
  }, [personId])

  useTheaContext({
    module: 'reminders',
    screen: 'list',
    personId: scopeId,
    entities: rows.slice(0, 50).map((r) => ({ type: 'reminder', id: r.id, label: r.title })),
    selection: selected ? { type: 'reminder', id: selected.id, label: selected.title } : null,
    viewText: `${t('title')} › ${t(`views.${view}`)}`,
  })

  const select = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('reminder', id)
    else next.delete('reminder')
    setParams(next, { replace: true })
  }

  const sync = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/reminders/sync-all')),
    onSuccess: async (result) => {
      toast(t('toast.synced', { count: result?.created ?? 0 }))
      await invalidate()
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })

  const personFor = (id: string) => persons.find((p) => p.id === id)
  const dueSoonDays = counts.data?.dueSoonDays ?? 14

  return (
    <Page
      title={t('title')}
      actions={
        <>
          {anyWritable && (
            <Button variant="ghost" icon="refresh" busy={sync.isPending} onClick={() => sync.mutate()}>
              {t('actions.sync')}
            </Button>
          )}
          {anyWritable && (
            <Button variant="primary" icon="plus" onClick={() => setDialog({ open: true, edit: null })}>
              {t('actions.new')}
            </Button>
          )}
        </>
      }
    >
      <div className="rem-toolbar">
        <div className="rem-chips" role="group" aria-label={t('fields.status')}>
          {VIEWS.map((v) => (
            <StatusChip key={v} tone={CHIP_TONE[v]} pressed={view === v} count={countFor(counts.data, v)} onClick={() => setView(v)}>
              {t(`views.${v}`)}
            </StatusChip>
          ))}
        </div>
        {person && persons.length > 0 && (
          <div className="seg" role="group" aria-label={t('scope.label')}>
            <button type="button" aria-pressed={!family} onClick={() => setFamily(false)}>
              {person.displayName}
            </button>
            <button type="button" aria-pressed={family} onClick={() => setFamily(true)}>
              {t('scope.family')}
            </button>
          </div>
        )}
      </div>
      {persons.length === 0 && !list.isPending && (
        <EmptyState icon="users" title={t('noPerson')} action={<Link className="btn primary" to="/persons">{t('managePersons')}</Link>} />
      )}
      {list.isPending && <LoadingLine label={t('common:state.loading')} />}
      {list.error && <EmptyState error icon="alert" title={reminderError(list.error, t)} />}
      {list.data && persons.length > 0 && (
        <Table
          rows={rows}
          rowKey={(r) => r.id}
          selectedKey={selectedId}
          onRowClick={(r) => select(r.id)}
          caption={t('title')}
          empty={<EmptyState icon="bell" title={t(`empty.${view}`, { days: dueSoonDays })} text={view === 'open' ? t('empty.text') : undefined} />}
          columns={[
            {
              key: 'title',
              header: t('fields.title'),
              render: (r) => (
                <span className="rem-title">
                  <strong>{r.title}</strong>
                  {r.rrule && <small>{t('repeating')}</small>}
                </span>
              ),
            },
            ...(showPerson
              ? [
                  {
                    key: 'person',
                    header: t('fields.person'),
                    render: (r: Reminder) => {
                      const p = personFor(r.personId)
                      return p ? <PersonBadge name={p.displayName} color={p.color} /> : '–'
                    },
                  },
                ]
              : []),
            { key: 'due', header: t('fields.due'), render: (r) => <DueCell reminder={r} /> },
            { key: 'source', header: t('fields.source'), render: (r) => sourceLabel(t, r.sourceModule) },
            {
              key: 'actions',
              header: <span className="sr-only">{t('fields.actions')}</span>,
              render: (r) => <RowActions reminder={r} canWrite={personFor(r.personId)?.canWrite ?? false} />,
            },
          ]}
        />
      )}
      {selected && (
        <ContextPanel
          selectionKey={selected.id}
          tabs={[
            {
              id: 'details',
              content: (
                <ReminderDetails
                  key={selected.id}
                  reminder={selected}
                  person={selectedPerson}
                  canWrite={canWriteSelected}
                  onEdit={() => setDialog({ open: true, edit: selected })}
                  onDeleted={() => select(null)}
                />
              ),
            },
            { id: 'notes', content: <NotesPanel key={selected.id} targetType="reminder" targetId={selected.id} canWrite={canWriteSelected} /> },
          ]}
        />
      )}
      <ReminderDialog
        open={dialog.open}
        reminder={dialog.edit}
        defaultPersonId={personId}
        onClose={() => setDialog({ open: false, edit: null })}
        onSaved={(saved) => select(saved.id)}
      />
    </Page>
  )
}
