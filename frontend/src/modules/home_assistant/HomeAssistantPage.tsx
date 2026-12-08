/** Home Assistant onboarding: issue explicitly scoped, person-bound credentials and install the native integration. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, useRef, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap, type Schemas } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, Field, Icon, Input, LoadingLine, Panel, PersonBadge, useToast, type IconName } from '@/core/ui'
import './home-assistant.css'

const STATUS_PATH = '/api/v1/home_assistant/status'
const SNAPSHOT_PATH = '/api/v1/home_assistant/snapshot'
const PACKAGE_PATH = '/api/v1/home_assistant/package'
const TOKENS_KEY = ['auth', 'tokens'] as const

type Token = Schemas['ApiTokenRead']
type CreatedToken = Schemas['ApiTokenCreated']

const SCOPE_ITEMS = [
  { scope: 'ha.read', label: 'read', icon: 'link' },
  { scope: 'ha.vitals', label: 'vitals', icon: 'activity' },
  { scope: 'ha.labs', label: 'labs', icon: 'flask' },
  { scope: 'ha.reminders', label: 'reminders', icon: 'bell' },
  { scope: 'ha.records', label: 'records', icon: 'clipboard' },
  { scope: 'ha.journal', label: 'journal', icon: 'calendar' },
  { scope: 'ha.ai', label: 'ai', icon: 'sparkle' },
  { scope: 'ha.ingest', label: 'ingest', icon: 'upload' },
  { scope: 'ha.reminders.write', label: 'complete', icon: 'check' },
  { scope: 'ha.journal.write', label: 'event', icon: 'pencil' },
  { scope: 'ha.login', label: 'login', icon: 'external' },
] as const satisfies readonly { scope: string; label: string; icon: IconName }[]

type HaScope = typeof SCOPE_ITEMS[number]['scope']
const WRITES = new Set<HaScope>(['ha.ingest', 'ha.reminders.write', 'ha.journal.write', 'ha.login'])
const DEFAULT_SCOPES: HaScope[] = ['ha.read', 'ha.vitals']
const WRITE_PARENTS: Partial<Record<HaScope, HaScope>> = { 'ha.reminders.write': 'ha.reminders', 'ha.journal.write': 'ha.journal' }

/** Base URL is used for installation instructions only; never send a token to a user-entered address. */
export function normalizeHaBaseUrl(value: string): string | null {
  try {
    const url = new URL(value.trim())
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash || url.pathname !== '/') return null
    return url.origin
  } catch {
    return null
  }
}

function initialBaseUrl() {
  return typeof location !== 'undefined' ? location.origin : ''
}

function isLoopback(base: string) {
  const host = new URL(base).hostname.toLowerCase()
  return host === 'localhost' || host === '[::1]' || host.startsWith('127.') || host.endsWith('.localhost')
}

function useCopy() {
  const toast = useToast()
  const { t } = useTranslation('home_assistant')
  return async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      toast(t('copySuccess'))
    } catch {
      toast(t('copyFailed'), { tone: 'error' })
    }
  }
}

function ScopeBadge({ scope }: { scope: string }) {
  const { t } = useTranslation('home_assistant')
  const item = SCOPE_ITEMS.find((entry) => entry.scope === scope)
  return <Badge tone={WRITES.has(scope as HaScope) ? 'warn' : 'neutral'} title={scope}>{item ? t(`scopes.${item.label}.title`) : scope}</Badge>
}

function StepTitle({ number, title }: { number: number; title: string }) {
  return <span className="ha-step-title"><span className="ha-step-number" aria-hidden="true">{number}</span>{title}</span>
}

function TokenSecret({ token, onClose }: { token: CreatedToken; onClose: () => void }) {
  const { t } = useTranslation('home_assistant')
  const queryClient = useQueryClient()
  const copy = useCopy()
  const [testState, setTestState] = useState<'idle' | 'pending' | 'ok' | 'error'>('idle')

  // This is a bearer-token check against this same app only, not a request to the editable setup URL.
  // Do not store the secret in a query/mutation cache, logs, a link, or persistent browser state.
  async function testToken() {
    setTestState('pending')
    try {
      const response = await fetch(STATUS_PATH, {
        method: 'GET', credentials: 'omit', cache: 'no-store', redirect: 'error',
        headers: { Authorization: `Bearer ${token.token}` },
      })
      if (!response.ok) throw new Error('status')
      const status = await response.json() as { apiVersion?: unknown; personId?: unknown; capabilities?: unknown }
      if (status.apiVersion !== 1 || status.personId !== token.personId || !Array.isArray(status.capabilities) || !status.capabilities.includes('ha.read')) throw new Error('status')
      setTestState('ok')
      void queryClient.invalidateQueries({ queryKey: TOKENS_KEY })
    } catch {
      setTestState('error')
    }
  }

  return (
    <div className="ha-secret stack" role="region" aria-label={t('secret.title')}>
      <div className="row wrap">
        <Icon name="key" />
        <strong>{t('secret.title')}</strong>
        <Badge tone="warn">{t('secret.once')}</Badge>
      </div>
      <p className="small">{t('secret.hint')}</p>
      <Input value={token.token} readOnly aria-label={t('secret.token')} className="mono ha-secret-input" autoComplete="off" spellCheck={false} onFocus={(event) => event.currentTarget.select()} />
      <div className="row wrap">
        <Button size="small" icon="clipboard" onClick={() => void copy(token.token)}>{t('secret.copy')}</Button>
        <Button size="small" icon="link" busy={testState === 'pending'} onClick={() => void testToken()}>{t('secret.test')}</Button>
        <Button size="small" variant="ghost" onClick={onClose}>{t('secret.hide')}</Button>
      </div>
      {testState === 'ok' && <p className="ha-test-state" role="status"><Icon name="check" /> {t('secret.testOk')}</p>}
      {testState === 'error' && <p className="field-error" role="alert">{t('secret.testError')}</p>}
      <p className="tiny muted">{t('secret.testHint')}</p>
    </div>
  )
}

function TokenCreator({ person }: { person: Person }) {
  const { t } = useTranslation('home_assistant')
  const queryClient = useQueryClient()
  const [name, setName] = useState('Home Assistant')
  const [scopes, setScopes] = useState<HaScope[]>(DEFAULT_SCOPES)
  const [secret, setSecret] = useState<CreatedToken | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const submitting = useRef(false)

  const toggle = (scope: HaScope, checked: boolean) => {
    if (scope === 'ha.read') return
    setScopes((current) => {
      if (checked) return current.includes(scope) ? current : [...current, scope]
      return current.filter((entry) => entry !== scope && WRITE_PARENTS[entry] !== scope)
    })
  }

  async function create(event: FormEvent) {
    event.preventDefault()
    if (submitting.current || !person.canWrite || !name.trim()) return
    submitting.current = true
    setBusy(true)
    setError(null)
    setSecret(null)
    try {
      const result = await unwrap(api.POST('/api/v1/auth/tokens', {
        body: { name: name.trim(), personId: person.id, scopes: SCOPE_ITEMS.filter(({ scope }) => scopes.includes(scope)).map(({ scope }) => scope) },
      }))
      setSecret(result)
      await queryClient.invalidateQueries({ queryKey: TOKENS_KEY })
    } catch (cause) {
      setError(errorMessage(cause, t, 'home_assistant'))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  return (
    <Panel title={<StepTitle number={1} title={t('permissions.title')} />} actions={<PersonBadge name={person.displayName} color={person.color} />}>
      <div className="stack ha-panel-content">
        <p className="small muted">{t('permissions.hint')}</p>
        {!person.canWrite ? <EmptyState compact icon="shield" title={t('permissions.readOnly')} text={t('permissions.readOnlyHint')} /> : (
          <form onSubmit={(event) => void create(event)} className="stack ha-form">
            <Field label={t('permissions.name')}>
              <Input value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} disabled={busy} />
            </Field>
            <fieldset className="ha-fieldset">
              <legend>{t('permissions.read')}</legend>
              <div className="ha-scope-grid">
                {SCOPE_ITEMS.filter(({ scope }) => !WRITES.has(scope)).map(({ scope, label, icon }) => (
                  <label key={scope} className="ha-scope-option" data-checked={scopes.includes(scope)}>
                    <input type="checkbox" aria-label={t(`scopes.${label}.title`)} aria-describedby={`ha-scope-${label}`} checked={scopes.includes(scope)} disabled={busy || scope === 'ha.read'} onChange={(event) => toggle(scope, event.target.checked)} />
                    <Icon name={icon} />
                    <span><strong>{t(`scopes.${label}.title`)}</strong><small id={`ha-scope-${label}`}>{t(`scopes.${label}.hint`)}</small></span>
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset className="ha-fieldset">
              <legend>{t('permissions.write')}</legend>
              <p className="small muted">{t('permissions.writeHint')}</p>
              <div className="ha-scope-grid">
                {SCOPE_ITEMS.filter(({ scope }) => WRITES.has(scope)).map(({ scope, label, icon }) => {
                  const parent = WRITE_PARENTS[scope]
                  return (
                    <label className="ha-scope-option" data-checked={scopes.includes(scope)} key={scope}>
                      <input type="checkbox" aria-label={t(`scopes.${label}.title`)} aria-describedby={`ha-scope-${label}`} checked={scopes.includes(scope)} disabled={busy || Boolean(parent && !scopes.includes(parent))} onChange={(event) => toggle(scope, event.target.checked)} />
                      <Icon name={icon} />
                      <span><strong>{t(`scopes.${label}.title`)}</strong><small id={`ha-scope-${label}`}>{t(`scopes.${label}.hint`)}</small></span>
                    </label>
                  )
                })}
              </div>
            </fieldset>
            <div className="ha-form-actions row wrap">
              <Button variant="primary" icon="key" type="submit" busy={busy} disabled={!name.trim() || Boolean(secret)}>{t('permissions.create')}</Button>
              <span className="small muted">{t('permissions.bound', { name: person.displayName })}</span>
            </div>
            {error && <p className="field-error" role="alert">{error}</p>}
          </form>
        )}
        {secret && <TokenSecret token={secret} onClose={() => setSecret(null)} />}
      </div>
    </Panel>
  )
}

function NativeSetup() {
  const { t } = useTranslation('home_assistant')
  const [value, setValue] = useState(initialBaseUrl)
  const base = normalizeHaBaseUrl(value)
  const copy = useCopy()

  return (
    <Panel title={<StepTitle number={2} title={t('setup.title')} />}>
      <div className="stack ha-panel-content">
        <p className="small muted">{t('setup.hint')}</p>
        <div className="ha-download">
          <Icon name="box" size={28} />
          <div><strong>{t('setup.package')}</strong><p className="small muted">{t('setup.packageHint')}</p></div>
          <a className="btn primary" href={PACKAGE_PATH} download><Icon name="download" /> {t('setup.download')}</a>
        </div>
        <ol className="ha-install-list">
          <li>{t('setup.extract')} <code>custom_components/gesundheitsakte</code></li>
          <li>{t('setup.restart')}</li>
          <li>{t('setup.add')}</li>
          <li>{t('setup.enter')}</li>
          <li>{t('setup.choose')}</li>
        </ol>
        <div className="ha-connection">
          <Field label={t('setup.url')} hint={t('setup.urlHint')} error={!base ? t('setup.invalidUrl') : undefined}>
            <Input value={value} type="url" inputMode="url" placeholder="https://gesundheitsakte.home.arpa" onChange={(event) => setValue(event.target.value)} spellCheck={false} autoComplete="off" />
          </Field>
          {base && <div className="stack">
            {isLoopback(base) && <div className="note-strip"><Icon name="info" /><p className="small">{t('setup.loopback')}</p></div>}
            {base.startsWith('http:') && <div className="note-strip"><Icon name="alert" /><p className="small">{t('setup.http')}</p></div>}
            <div className="row wrap"><code className="ha-code mono">{base}</code><Button icon="clipboard" size="small" onClick={() => void copy(base)}>{t('setup.copyUrl')}</Button></div>
          </div>}
          <p className="tiny muted">{t('setup.urlLocalOnly')}</p>
        </div>
      </div>
    </Panel>
  )
}

function Connections({ person }: { person: Person }) {
  const { t } = useTranslation('home_assistant')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirm, setConfirm] = useState<Token | null>(null)
  const tokens = useQuery({ queryKey: TOKENS_KEY, queryFn: () => unwrap(api.GET('/api/v1/auth/tokens')) })
  const revoke = useMutation({
    mutationFn: (token: Token) => unwrap(api.DELETE('/api/v1/auth/tokens/{token_id}', { params: { path: { token_id: token.id } } })),
    onSuccess: async () => {
      setConfirm(null)
      await queryClient.invalidateQueries({ queryKey: TOKENS_KEY })
      toast(t('connections.revoked'))
    },
  })
  const connections = (tokens.data?.items ?? []).filter((token) => token.personId === person.id && token.scopes.includes('ha.read'))

  return (
    <Panel title={<StepTitle number={3} title={t('connections.title')} />} actions={<Button icon="refresh" size="small" busy={tokens.isFetching} onClick={() => void tokens.refetch()}>{t('connections.refresh')}</Button>}>
      <div className="stack ha-panel-content">
        <p className="small muted">{t('connections.hint')}</p>
        {tokens.isPending && <LoadingLine label={t('common:state.loading')} />}
        {tokens.error && <p className="field-error" role="alert">{errorMessage(tokens.error, t)}</p>}
        {tokens.data && (connections.length === 0 ? <EmptyState compact icon="link" title={t('connections.empty')} /> : (
          <ul className="ha-connections">
            {connections.map((token) => (
              <li key={token.id} className="ha-connection-card">
                <div className="row wrap ha-connection-head">
                  <strong>{token.name}</strong>
                  <Badge tone={token.revokedAt ? 'neutral' : 'info'}>{token.revokedAt ? t('connections.revokedBadge') : t('connections.valid')}</Badge>
                  {!token.revokedAt && <Button size="small" variant="danger" onClick={() => { revoke.reset(); setConfirm(token) }}>{t('connections.revoke')}</Button>}
                </div>
                <p className="tiny muted"><code>{token.tokenPrefix}…</code> · {t('connections.lastUsed')}: {token.lastUsedAt ? formatDateTime(token.lastUsedAt) : t('connections.neverUsed')}</p>
                <div className="row wrap">{token.scopes.map((scope) => <ScopeBadge key={scope} scope={scope} />)}</div>
              </li>
            ))}
          </ul>
        ))}
      </div>
      <Dialog open={confirm !== null} title={t('connections.confirmTitle')} onClose={() => { if (!revoke.isPending) setConfirm(null) }} footer={
        <>
          <Button variant="ghost" disabled={revoke.isPending} onClick={() => setConfirm(null)}>{t('common:actions.cancel')}</Button>
          <Button variant="danger-primary" busy={revoke.isPending} onClick={() => confirm && revoke.mutate(confirm)}>{t('connections.revoke')}</Button>
        </>
      }>
        <p>{t('connections.confirmText', { name: confirm?.name ?? '' })}</p>
        {revoke.error && <p role="alert" className="field-error">{errorMessage(revoke.error, t)}</p>}
      </Dialog>
    </Panel>
  )
}

const SERVICES = [
  { name: 'gesundheitsakte.send_measurement', key: 'measurement', scope: ['ha.ingest'] },
  { name: 'gesundheitsakte.list_reminders', key: 'listReminders', scope: ['ha.reminders'] },
  { name: 'gesundheitsakte.complete_reminder', key: 'reminder', scope: ['ha.reminders', 'ha.reminders.write'] },
  { name: 'gesundheitsakte.log_event', key: 'event', scope: ['ha.journal.write'] },
  { name: 'gesundheitsakte.ask', key: 'ask', scope: ['ha.ai'] },
  { name: 'gesundheitsakte.create_lab_report', key: 'report', scope: ['ha.ai', 'ha.labs'] },
] as const

function AutomationGuide() {
  const { t } = useTranslation('home_assistant')
  return (
    <Panel title={t('automation.title')}>
      <div className="stack ha-panel-content">
        <p className="small muted">{t('automation.hint')}</p>
        <div className="ha-service-list">
          {SERVICES.map(({ name, key, scope }) => <div key={name}><code className="mono">{name}</code><p className="small">{t(`automation.services.${key}`)}</p><div className="row wrap">{scope.map((item) => <ScopeBadge key={item} scope={item} />)}</div></div>)}
        </div>
        <div className="note-strip"><Icon name="shield" /><p className="small">{t('automation.ai')}</p></div>
        <div className="ha-endpoints">
          <p className="small muted">{t('automation.endpoints')}</p>
          <code>GET {STATUS_PATH}</code><code>GET {SNAPSHOT_PATH}</code>
        </div>
        <Link className="btn" to="/vitals/integrations"><Icon name="link" />{t('automation.legacy')}</Link>
        <p className="tiny muted">{t('automation.legacyHint')}</p>
      </div>
    </Panel>
  )
}

export default function HomeAssistantPage() {
  const { t } = useTranslation('home_assistant')
  const { person, loading } = useActivePerson()
  useTheaContext({ module: 'home_assistant', screen: 'setup', personId: null, viewText: t('nav.title') })
  return <Page title={t('nav.title')}>
    <div className="ha-workspace">
      <header className="ha-hero">
        <div className="ha-hero-icon"><Icon name="home" size={38} /></div>
        <div><div className="row wrap"><h2>{t('headline')}</h2><Badge tone="info">{t('native')}</Badge></div><p>{t('intro')}</p></div>
      </header>
      <div className="ha-directions">
        <div><Icon name="activity" size={22} /><div><strong>{t('directions.read')}</strong><p className="small muted">{t('directions.readHint')}</p></div></div>
        <div><Icon name="upload" size={22} /><div><strong>{t('directions.write')}</strong><p className="small muted">{t('directions.writeHint')}</p></div></div>
        <div><Icon name="sparkle" size={22} /><div><strong>{t('directions.ai')}</strong><p className="small muted">{t('directions.aiHint')}</p></div></div>
      </div>
      <div className="note-strip ha-privacy"><Icon name="shield" /><div><strong>{t('privacy.title')}</strong><p className="small">{t('privacy.text')}</p></div></div>
      {loading ? <LoadingLine label={t('common:state.loading')} /> : person ? (
        <div className="ha-setup-grid" key={person.id}>
          <TokenCreator person={person} />
          <NativeSetup />
          <Connections person={person} />
          <AutomationGuide />
        </div>
      ) : <><EmptyState icon="users" title={t('noPerson')} text={t('noPersonHint')} /><NativeSetup /><AutomationGuide /></>}
    </div>
  </Page>
}
