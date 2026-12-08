/**
 * Settings › Benachrichtigungen (admins): daily Apprise digest (titles only unless opted in), calendar privacy
 * options, Apprise channels with test send, digest preview / send now, reminder sync status.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap, type Schemas } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Button, Checkbox, EmptyState, Field, Input, LoadingLine, Select, useToast } from '@/core/ui'
import { useReminderInvalidate } from './ReminderActions'
import { reminderError, reminderKeys } from './api'
import './reminders.css'

type Notify = Schemas['NotifySettings']
type Channel = Schemas['ChannelRead']
type Preview = Schemas['DigestPreview']

const HOURS = Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: `${String(h).padStart(2, '0')}:00` }))

function isNotify(value: unknown): value is Notify {
  return typeof value === 'object' && value !== null && 'digestEnabled' in value
}

function DigestForm({ settings }: { settings: Notify }) {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [form, setForm] = useState({
    digestEnabled: settings.digestEnabled,
    digestHour: settings.digestHour,
    digestDetails: settings.digestDetails,
    dueSoonDays: settings.dueSoonDays,
    icalPersonNames: settings.icalPersonNames,
    icalDetails: settings.icalDetails,
  })
  useEffect(() => {
    setForm({
      digestEnabled: settings.digestEnabled,
      digestHour: settings.digestHour,
      digestDetails: settings.digestDetails,
      dueSoonDays: settings.dueSoonDays,
      icalPersonNames: settings.icalPersonNames,
      icalDetails: settings.icalDetails,
    })
  }, [settings])
  const save = useMutation({
    mutationFn: () => unwrap(api.PUT('/api/v1/reminders/notify-settings', { body: form })),
    onSuccess: async (data) => {
      queryClient.setQueryData(reminderKeys.notify, data)
      await queryClient.invalidateQueries({ queryKey: ['reminders'] })
      toast(t('common:state.saved'))
    },
  })
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm((f) => ({ ...f, [key]: value }))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  const last = settings.lastDigest as { at?: string; count?: number; sent?: boolean } | null
  return (
    <form onSubmit={submit}>
      <section className="settings-section">
        <h3>{t('settings.notify.digest')}</h3>
        <p className="tiny muted section-hint">{t('settings.notify.digestHint')}</p>
        <div className="rem-stack">
          <Checkbox label={t('settings.notify.digestEnabled')} checked={form.digestEnabled} onChange={(e) => set('digestEnabled', e.target.checked)} />
          <div className="rem-form-row">
            <Field label={t('settings.notify.hour')} className="rem-narrow">
              <Select value={String(form.digestHour)} onChange={(e) => set('digestHour', Number(e.target.value))} options={HOURS} />
            </Field>
            <Field label={t('settings.notify.dueSoonDays')}>
              <Input
                type="number"
                min={1}
                max={365}
                value={form.dueSoonDays}
                onChange={(e) => set('dueSoonDays', Math.max(1, Math.min(365, Number(e.target.value) || 1)))}
              />
            </Field>
          </div>
          <Checkbox label={t('settings.notify.details')} checked={form.digestDetails} onChange={(e) => set('digestDetails', e.target.checked)} />
          <p className="rem-hint">{t('settings.notify.detailsHint')}</p>
          <p className="rem-meta">
            {t('settings.notify.lastDigest')}:{' '}
            {last?.at
              ? `${formatDateTime(last.at)} · ${last.sent ? t('settings.notify.sent', { count: last.count ?? 0 }) : t('settings.notify.notSent')}`
              : '–'}
            {' · '}
            {t('settings.notify.nextDigest')}: {settings.nextDigest ? formatDateTime(settings.nextDigest) : '–'}
          </p>
        </div>
      </section>
      <section className="settings-section">
        <h3>{t('settings.notify.calendar')}</h3>
        <div className="rem-stack">
          <Checkbox label={t('settings.notify.icalPersonNames')} checked={form.icalPersonNames} onChange={(e) => set('icalPersonNames', e.target.checked)} />
          <Checkbox label={t('settings.notify.icalDetails')} checked={form.icalDetails} onChange={(e) => set('icalDetails', e.target.checked)} />
          <p className="rem-hint">{t('settings.notify.icalDetailsHint')}</p>
        </div>
      </section>
      {save.error && <p className="field-error">{reminderError(save.error, t)}</p>}
      <Button type="submit" variant="primary" busy={save.isPending}>
        {t('settings.notify.save')}
      </Button>
    </form>
  )
}

function Channels() {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [label, setLabel] = useState('')
  const [url, setUrl] = useState('')
  const channels = useQuery({ queryKey: reminderKeys.channels, queryFn: () => unwrap(api.GET('/api/v1/reminders/channels')) })
  const rows: Channel[] = Array.isArray(channels.data) ? channels.data : []
  const refresh = () => queryClient.invalidateQueries({ queryKey: reminderKeys.channels })

  const create = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/reminders/channels', { body: { label: label.trim(), url: url.trim(), enabled: true } })),
    onSuccess: async () => {
      setLabel('')
      setUrl('')
      toast(t('settings.notify.added'))
      await refresh()
    },
  })
  const update = useMutation({
    mutationFn: ({ channel, enabled }: { channel: Channel; enabled: boolean }) =>
      unwrap(api.PATCH('/api/v1/reminders/channels/{channel_id}', { params: { path: { channel_id: channel.id } }, body: { enabled } })),
    onSuccess: refresh,
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  const remove = useMutation({
    mutationFn: (channel: Channel) =>
      unwrap(api.DELETE('/api/v1/reminders/channels/{channel_id}', { params: { path: { channel_id: channel.id } } })),
    onSuccess: async () => {
      toast(t('settings.notify.channelDeleted'))
      await refresh()
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  const test = useMutation({
    mutationFn: (channel: Channel) =>
      unwrap(api.POST('/api/v1/reminders/channels/{channel_id}/test', { params: { path: { channel_id: channel.id } } })),
    onSuccess: async (result) => {
      if (result?.sent) toast(t('settings.notify.testSent'))
      else toast(t('settings.notify.testFailed', { error: result?.error ?? '–' }), { tone: 'error' })
      await refresh()
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (url.trim()) create.mutate()
  }
  return (
    <section className="settings-section">
      <h3>{t('settings.notify.channels')}</h3>
      <p className="tiny muted section-hint">{t('settings.notify.channelsHint')}</p>
      {channels.isPending && <LoadingLine label={t('common:state.loading')} />}
      {channels.data !== undefined && rows.length === 0 && <EmptyState compact icon="bell" title={t('settings.notify.noChannels')} />}
      {rows.length > 0 && (
        <ul className="rem-channels">
          {rows.map((channel) => (
            <li key={channel.id} className="rem-channel">
              <div className="rem-channel-main">
                <strong>{channel.label || channel.urlMasked}</strong>
                <span className="mono rem-meta">{channel.urlMasked}</span>
                <span className="rem-meta">
                  {t('settings.notify.lastSent')}: {channel.lastSentAt ? formatDateTime(channel.lastSentAt) : '–'}
                  {channel.lastError ? ` · ${t('settings.notify.lastError')}: ${channel.lastError}` : ''}
                </span>
              </div>
              <Checkbox
                label={t('settings.notify.enabled')}
                checked={channel.enabled}
                onChange={(e) => update.mutate({ channel, enabled: e.target.checked })}
              />
              <Button size="small" busy={test.isPending && test.variables?.id === channel.id} onClick={() => test.mutate(channel)}>
                {t('settings.notify.test')}
              </Button>
              <Button size="small" variant="danger" icon="trash" busy={remove.isPending && remove.variables?.id === channel.id} onClick={() => remove.mutate(channel)}>
                {t('settings.notify.deleteChannel')}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={submit} className="rem-form-row rem-add-form">
        <Field label={t('settings.notify.label')} className="rem-narrow">
          <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} />
        </Field>
        <Field label={t('settings.notify.url')}>
          <Input value={url} onChange={(e) => setUrl(e.target.value)} maxLength={2000} placeholder="ntfy://mein-thema" autoComplete="off" spellCheck={false} />
        </Field>
        <Button type="submit" icon="plus" busy={create.isPending} disabled={!url.trim()}>
          {t('settings.notify.add')}
        </Button>
      </form>
      {create.error && <p className="field-error">{reminderError(create.error, t)}</p>}
    </section>
  )
}

function DigestPreviewSection() {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [preview, setPreview] = useState<Preview | null>(null)
  const load = useMutation({
    mutationFn: () => unwrap(api.GET('/api/v1/reminders/digest/preview')),
    onSuccess: (data) => setPreview(data),
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  const send = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/reminders/digest/send')),
    onSuccess: async (result) => {
      const reason = result?.sent ? 'sent' : (result?.reason ?? 'send_failed')
      toast(t(`settings.notify.sendResult.${reason}`, { defaultValue: reason }), { tone: result?.sent ? 'default' : 'info' })
      await queryClient.invalidateQueries({ queryKey: reminderKeys.notify })
      await queryClient.invalidateQueries({ queryKey: reminderKeys.channels })
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  return (
    <section className="settings-section">
      <h3>{t('settings.notify.preview')}</h3>
      <p className="tiny muted section-hint">{t('settings.notify.previewHint')}</p>
      <div className="row wrap">
        <Button icon="search" busy={load.isPending} onClick={() => load.mutate()}>
          {t('settings.notify.previewLoad')}
        </Button>
        <Button icon="bell" busy={send.isPending} onClick={() => send.mutate()}>
          {t('settings.notify.sendNow')}
        </Button>
      </div>
      {preview && (
        <pre className="rem-pre" aria-label={t('settings.notify.preview')}>
          {preview.count > 0 ? `${preview.title}\n\n${preview.body}` : t('settings.notify.previewEmpty')}
        </pre>
      )}
    </section>
  )
}

function SyncSection({ settings }: { settings: Notify }) {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const invalidate = useReminderInvalidate()
  const sync = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/reminders/sync-all')),
    onSuccess: async (result) => {
      toast(t('toast.synced', { count: result?.created ?? 0 }))
      await invalidate()
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })
  const last = settings.lastSync as { at?: string; persons?: number; created?: number } | null
  return (
    <section className="settings-section">
      <h3>{t('settings.notify.sync')}</h3>
      <p className="tiny muted section-hint">{t('settings.notify.syncHint')}</p>
      <p className="rem-meta">
        {t('settings.notify.lastSync')}:{' '}
        {last?.at ? t('settings.notify.syncInfo', { at: formatDateTime(last.at), persons: last.persons ?? 0, created: last.created ?? 0 }) : '–'}
        {' · '}
        {t('settings.notify.nextSync')}: {settings.nextSync ? formatDateTime(settings.nextSync) : '–'}
      </p>
      <Button icon="refresh" busy={sync.isPending} onClick={() => sync.mutate()}>
        {t('actions.sync')}
      </Button>
    </section>
  )
}

export default function NotifySettings() {
  const { t } = useTranslation('reminders')
  const settings = useQuery({ queryKey: reminderKeys.notify, queryFn: () => unwrap(api.GET('/api/v1/reminders/notify-settings')) })
  if (settings.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (settings.error) return <EmptyState compact error icon="alert" title={reminderError(settings.error, t)} />
  const data = isNotify(settings.data) ? settings.data : null
  return (
    <div>
      <h2 className="sr-only">{t('settings.notify.title')}</h2>
      {data && <DigestForm settings={data} />}
      <Channels />
      <DigestPreviewSection />
      {data && <SyncSection settings={data} />}
    </div>
  )
}
