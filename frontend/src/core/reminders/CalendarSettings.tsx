/**
 * Settings › Kalender-Abo (all users): API token with scope `calendar` for the iCal feed
 * `GET /api/v1/reminders/calendar.ics`. The key is shown once; Basic auth is recommended over `?token=`.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap, type Schemas } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatDateTime } from '@/core/format'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Badge, Button, EmptyState, Field, Input, LoadingLine, Select, Table, useToast } from '@/core/ui'
import { reminderError, reminderKeys } from './api'
import './reminders.css'

type CalendarToken = Schemas['CalendarTokenRead']
type CreatedToken = Schemas['CalendarTokenCreated']

/** Feed URLs for a freshly created token (built from the current origin). */
export function feedUrls(token: string, feedPath: string, loc: Pick<Location, 'protocol' | 'host' | 'origin'> = location) {
  return {
    plain: `${loc.origin}${feedPath}`,
    basic: `${loc.protocol}//kalender:${encodeURIComponent(token)}@${loc.host}${feedPath}`,
    query: `${loc.origin}${feedPath}?token=${encodeURIComponent(token)}`,
  }
}

function CopyRow({ value, label }: { value: string; label: string }) {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const copy = () => {
    const clip = typeof navigator !== 'undefined' ? navigator.clipboard : undefined
    if (!clip) return
    void clip.writeText(value).then(() => toast(t('settings.calendar.copied')))
  }
  return (
    <div className="rem-url-row">
      <code className="rem-url" aria-label={label}>
        {value}
      </code>
      <Button size="small" onClick={copy}>
        {t('settings.calendar.copy')}
      </Button>
    </div>
  )
}

export default function CalendarSettings() {
  const { t } = useTranslation('reminders')
  const toast = useToast()
  const queryClient = useQueryClient()
  const { isAdmin } = useAuth()
  const { persons, personId: activeId } = useActivePerson()
  const [name, setName] = useState(() => t('settings.calendar.defaultName'))
  const [personId, setPersonId] = useState<string>(isAdmin ? '' : (activeId ?? persons[0]?.id ?? ''))
  const [created, setCreated] = useState<CreatedToken | null>(null)
  useEffect(() => {
    if (!isAdmin && !personId && persons.length > 0) setPersonId(activeId ?? persons[0].id)
  }, [isAdmin, personId, persons, activeId])

  const tokens = useQuery({
    queryKey: reminderKeys.calendarTokens,
    queryFn: () => unwrap(api.GET('/api/v1/reminders/calendar-tokens')),
  })
  const rows: CalendarToken[] = Array.isArray(tokens.data) ? tokens.data : []

  const create = useMutation({
    mutationFn: () =>
      unwrap(api.POST('/api/v1/reminders/calendar-tokens', { body: { name: name.trim(), personId: personId || null } })),
    onSuccess: async (token) => {
      setCreated(token)
      await queryClient.invalidateQueries({ queryKey: reminderKeys.calendarTokens })
      await queryClient.invalidateQueries({ queryKey: ['auth', 'tokens'] })
    },
  })
  const revoke = useMutation({
    mutationFn: (token: CalendarToken) => unwrap(api.DELETE('/api/v1/auth/tokens/{token_id}', { params: { path: { token_id: token.id } } })),
    onSuccess: async () => {
      toast(t('settings.calendar.revoked'))
      await queryClient.invalidateQueries({ queryKey: reminderKeys.calendarTokens })
      await queryClient.invalidateQueries({ queryKey: ['auth', 'tokens'] })
    },
    onError: (error) => toast(reminderError(error, t), { tone: 'error' }),
  })

  const personName = (id: string | null) =>
    id ? (persons.find((p) => p.id === id)?.displayName ?? id) : t('settings.calendar.allPersons')
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (name.trim() && (isAdmin || personId)) create.mutate()
  }
  const urls = created ? feedUrls(created.token, created.feedPath) : null

  return (
    <div>
      <section className="settings-section">
        <h3>{t('settings.calendar.title')}</h3>
        <p className="tiny muted section-hint">{t('settings.calendar.hint')}</p>
        <form onSubmit={submit} className="rem-stack">
          <div className="rem-form-row">
            <Field label={t('settings.calendar.name')} hint={t('settings.calendar.nameHint')}>
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required />
            </Field>
            <Field label={t('settings.calendar.person')}>
              <Select
                value={personId}
                onChange={(e) => setPersonId(e.target.value)}
                placeholder={isAdmin ? t('settings.calendar.allPersons') : undefined}
                options={persons.map((p) => ({ value: p.id, label: p.displayName }))}
              />
            </Field>
          </div>
          {create.error && <p className="field-error">{reminderError(create.error, t)}</p>}
          <div>
            <Button type="submit" variant="primary" icon="calendar" busy={create.isPending} disabled={!name.trim() || (!isAdmin && !personId)}>
              {t('settings.calendar.create')}
            </Button>
          </div>
        </form>
      </section>
      {created && urls && (
        <section className="settings-section" aria-live="polite">
          <h4>{t('settings.calendar.createdTitle', { name: created.name })}</h4>
          <p className="tiny muted section-hint">{t('settings.calendar.createdHint')}</p>
          <div className="rem-url-block">
            <strong>{t('settings.calendar.basicUrl')}</strong>
            <CopyRow value={urls.basic} label={t('settings.calendar.basicUrl')} />
            <p className="rem-hint">{t('settings.calendar.basicHint')}</p>
          </div>
          <div className="rem-url-block">
            <strong>{t('settings.calendar.plainUrl')}</strong>
            <CopyRow value={urls.plain} label={t('settings.calendar.plainUrl')} />
            <span className="rem-meta">
              {t('settings.calendar.user')}: <span className="mono">kalender</span>
            </span>
            <strong>{t('settings.calendar.password')}</strong>
            <CopyRow value={created.token} label={t('settings.calendar.password')} />
          </div>
          <div className="rem-url-block">
            <strong>{t('settings.calendar.queryUrl')}</strong>
            <CopyRow value={urls.query} label={t('settings.calendar.queryUrl')} />
            <p className="note-strip warning">
              <span>{t('settings.calendar.queryHint')}</span>
            </p>
          </div>
          <div className="row">
            <Button size="small" variant="ghost" onClick={() => setCreated(null)}>
              {t('settings.calendar.hide')}
            </Button>
          </div>
        </section>
      )}
      <section className="settings-section">
        <h4>{t('settings.calendar.list')}</h4>
        {tokens.isPending && <LoadingLine label={t('common:state.loading')} />}
        {tokens.data !== undefined && (
          <Table
            rows={rows}
            rowKey={(token) => token.id}
            caption={t('settings.calendar.list')}
            empty={<EmptyState compact icon="calendar" title={t('settings.calendar.empty')} />}
            columns={[
              { key: 'name', header: t('settings.calendar.name'), render: (token) => <strong>{token.name}</strong> },
              { key: 'prefix', header: t('settings.calendar.prefix'), render: (token) => <span className="mono">{token.tokenPrefix}…</span> },
              { key: 'person', header: t('settings.calendar.person'), render: (token) => personName(token.personId) },
              {
                key: 'used',
                header: t('settings.calendar.lastUsed'),
                render: (token) => (token.lastUsedAt ? formatDateTime(token.lastUsedAt) : t('settings.calendar.never')),
              },
              {
                key: 'state',
                header: '',
                render: (token) =>
                  token.revokedAt ? (
                    <Badge tone="neutral">{t('settings.calendar.revokedBadge')}</Badge>
                  ) : (
                    <Button
                      size="small"
                      variant="danger"
                      busy={revoke.isPending && revoke.variables?.id === token.id}
                      onClick={() => revoke.mutate(token)}
                    >
                      {t('settings.calendar.revoke')}
                    </Button>
                  ),
              },
            ]}
          />
        )}
      </section>
    </div>
  )
}
