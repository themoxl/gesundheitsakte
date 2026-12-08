/**
 * Settings: Darstellung (design + language), API tokens, users (admins) and one tab per module settings panel
 * (`settingsPanels` in the module registry). Active tab is kept in `?tab=`.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { api, errorMessage, unwrap, type Schemas } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { DESIGNS } from '@/core/design'
import { formatDateTime } from '@/core/format'
import { setLanguage, type Language } from '@/core/i18n'
import { useDesignSwitch } from '@/core/layout/Menus'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { allSettingsPanels } from '@/core/registry'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Checkbox, Dialog, EmptyState, Field, Input, LoadingLine, Select, Table, Tabs, useToast } from '@/core/ui'

type User = Schemas['UserRead']
type Token = Schemas['ApiTokenRead']
const SCOPES = ['ingest', 'export', 'calendar'] as const

function AppearanceTab() {
  const { t, i18n } = useTranslation('settings')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [design, changeDesign] = useDesignSwitch()
  const saveLanguage = useMutation({
    mutationFn: (language: Language) => unwrap(api.PUT('/api/v1/settings/user', { body: { values: { language } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['settings'] })
      toast(t('common:state.saved'))
    },
  })
  return (
    <div>
      <section className="settings-section">
        <h3>{t('appearance.design')}</h3>
        <p className="tiny muted section-hint">{t('appearance.designHint')}</p>
        <div className="design-options" role="radiogroup" aria-label={t('appearance.design')}>
          {DESIGNS.map((d) => (
            <button key={d.id} type="button" role="radio" aria-checked={design === d.id} className="design-option" onClick={() => changeDesign(d.id)}>
              <span className="design-swatch" data-design-swatch={d.id} aria-hidden="true" />
              <span>
                {d.name}
                <small>{d.tones}</small>
              </span>
            </button>
          ))}
        </div>
      </section>
      <section className="settings-section">
        <h3>{t('appearance.language')}</h3>
        <Field label={t('appearance.language')}>
          <Select
            value={i18n.language === 'en' ? 'en' : 'de'}
            onChange={(e) => {
              const lang = e.target.value as Language
              setLanguage(lang)
              saveLanguage.mutate(lang)
            }}
            options={[
              { value: 'de', label: 'Deutsch' },
              { value: 'en', label: 'English' },
            ]}
          />
        </Field>
      </section>
    </div>
  )
}

function TokensTab() {
  const { t } = useTranslation('settings')
  const toast = useToast()
  const queryClient = useQueryClient()
  const { isAdmin } = useAuth()
  const { persons } = useActivePerson()
  const writable = persons.filter((p) => p.canWrite)
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<string[]>(['ingest'])
  const [personId, setPersonId] = useState(isAdmin ? '' : writable[0]?.id ?? '')
  const [secret, setSecret] = useState<Schemas['ApiTokenCreated'] | null>(null)
  const tokens = useQuery({ queryKey: ['auth', 'tokens'], queryFn: () => unwrap(api.GET('/api/v1/auth/tokens')) })
  const create = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/auth/tokens', { body: { name: name.trim(), scopes, personId: personId || null } })),
    onSuccess: async (created) => {
      setSecret(created)
      setName('')
      await queryClient.invalidateQueries({ queryKey: ['auth', 'tokens'] })
    },
  })
  const revoke = useMutation({
    mutationFn: (token: Token) => unwrap(api.DELETE('/api/v1/auth/tokens/{token_id}', { params: { path: { token_id: token.id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['auth', 'tokens'] })
      toast(t('tokens.revoked'))
    },
  })
  const personName = (id: string | null) => (id ? persons.find((p) => p.id === id)?.displayName ?? id : t('tokens.allPersons'))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  return (
    <div>
      <section className="settings-section">
        <h3>{t('tokens.title')}</h3>
        <p className="tiny muted section-hint">{t('tokens.hint')}</p>
        <form onSubmit={submit} className="token-form">
          <div className="field-row">
            <Field label={t('tokens.name')} hint={t('tokens.nameHint')}>
              <Input value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} />
            </Field>
            <Field label={t('tokens.person')}>
              <Select
                value={personId}
                onChange={(e) => setPersonId(e.target.value)}
                placeholder={isAdmin ? t('tokens.allPersons') : undefined}
                options={writable.map((p) => ({ value: p.id, label: p.displayName }))}
              />
            </Field>
          </div>
          <div className="field">
            <span className="field-label">{t('tokens.scopes')}</span>
            <div className="row wrap">
              {SCOPES.map((scope) => (
                <Checkbox
                  key={scope}
                  label={t(`tokens.scope.${scope}`)}
                  checked={scopes.includes(scope)}
                  onChange={(e) => setScopes((list) => (e.target.checked ? [...list, scope] : list.filter((s) => s !== scope)))}
                />
              ))}
            </div>
          </div>
          {create.error && <p className="field-error">{errorMessage(create.error, t)}</p>}
          <Button type="submit" variant="primary" icon="key" busy={create.isPending} disabled={!name.trim() || scopes.length === 0 || (!isAdmin && !personId)}>
            {t('tokens.create')}
          </Button>
        </form>
      </section>
      {secret && (
        <section className="settings-section">
          <h4>{t('tokens.createdTitle', { name: secret.name })}</h4>
          <p className="tiny muted section-hint">{t('tokens.createdHint')}</p>
          <div className="token-secret mono" aria-live="polite">
            {secret.token}
          </div>
          <div className="row">
            <Button size="small" onClick={() => void navigator.clipboard?.writeText(secret.token).then(() => toast(t('tokens.copied')))}>
              {t('tokens.copy')}
            </Button>
            <Button size="small" variant="ghost" onClick={() => setSecret(null)}>
              {t('tokens.hide')}
            </Button>
          </div>
        </section>
      )}
      <section className="settings-section">
        {tokens.isPending && <LoadingLine label={t('common:state.loading')} />}
        {tokens.data && (
          <Table
            rows={tokens.data.items}
            rowKey={(token) => token.id}
            caption={t('tokens.title')}
            empty={<EmptyState compact icon="key" title={t('tokens.empty')} />}
            columns={[
              { key: 'name', header: t('tokens.name'), render: (token) => <strong>{token.name}</strong> },
              { key: 'prefix', header: t('tokens.prefix'), render: (token) => <span className="mono">{token.tokenPrefix}…</span> },
              { key: 'scopes', header: t('tokens.scopes'), render: (token) => token.scopes.join(', ') },
              { key: 'person', header: t('tokens.person'), render: (token) => personName(token.personId) },
              { key: 'used', header: t('tokens.lastUsed'), render: (token) => formatDateTime(token.lastUsedAt) },
              {
                key: 'state',
                header: '',
                render: (token) =>
                  token.revokedAt ? (
                    <Badge tone="neutral">{t('tokens.revokedBadge')}</Badge>
                  ) : (
                    <Button size="small" variant="danger" busy={revoke.isPending && revoke.variables?.id === token.id} onClick={() => revoke.mutate(token)}>
                      {t('tokens.revoke')}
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

function UserDialog({ user, open, onClose }: { user: User | null; open: boolean; onClose: () => void }) {
  const { t } = useTranslation('settings')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [username, setUsername] = useState(user?.username ?? '')
  const [displayName, setDisplayName] = useState(user?.displayName ?? '')
  const [role, setRole] = useState<User['role']>(user?.role ?? 'member')
  const [isActive, setIsActive] = useState(user?.isActive ?? true)
  const [password, setPassword] = useState('')
  const save = useMutation({
    mutationFn: () =>
      user
        ? unwrap(
            api.PATCH('/api/v1/auth/users/{user_id}', {
              params: { path: { user_id: user.id } },
              body: { displayName, role, isActive, password: password || null },
            }),
          )
        : unwrap(api.POST('/api/v1/auth/users', { body: { username: username.trim(), displayName, role, password, personAccess: [] } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['auth', 'users'] })
      toast(t('common:state.saved'))
      onClose()
    },
  })
  return (
    <Dialog
      open={open}
      title={user ? t('users.editTitle', { name: user.username }) : t('users.createTitle')}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" type="submit" form="user-form" busy={save.isPending}>
            {t('common:actions.save')}
          </Button>
        </>
      }
    >
      <form
        id="user-form"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        {!user && (
          <Field label={t('users.username')}>
            <Input value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="off" />
          </Field>
        )}
        <Field label={t('users.displayName')}>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </Field>
        <Field label={t('users.role')} hint={t('users.roleHint')}>
          <Select
            value={role}
            onChange={(e) => setRole(e.target.value as User['role'])}
            options={[
              { value: 'member', label: t('users.roles.member') },
              { value: 'admin', label: t('users.roles.admin') },
            ]}
          />
        </Field>
        <Field label={user ? t('users.newPassword') : t('users.password')} hint={t('users.passwordHint')}>
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={8} required={!user} autoComplete="new-password" />
        </Field>
        {user && <Checkbox label={t('users.active')} checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />}
        {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
      </form>
    </Dialog>
  )
}

function UsersTab() {
  const { t } = useTranslation('settings')
  const toast = useToast()
  const queryClient = useQueryClient()
  const { me } = useAuth()
  const [editing, setEditing] = useState<User | 'new' | null>(null)
  const [deleting, setDeleting] = useState<User | null>(null)
  const users = useQuery({ queryKey: ['auth', 'users'], queryFn: () => unwrap(api.GET('/api/v1/auth/users')) })
  const remove = useMutation({
    mutationFn: (user: User) => unwrap(api.DELETE('/api/v1/auth/users/{user_id}', { params: { path: { user_id: user.id } } })),
    onSuccess: async () => {
      setDeleting(null)
      await queryClient.invalidateQueries({ queryKey: ['auth', 'users'] })
      toast(t('common:state.deleted'))
    },
  })
  return (
    <div>
      <section className="settings-section">
        <div className="toolbar">
          <div>
            <h3>{t('users.title')}</h3>
            <p className="tiny muted">{t('users.hint')}</p>
          </div>
          <Button variant="primary" icon="plus" onClick={() => setEditing('new')}>
            {t('users.create')}
          </Button>
        </div>
        {users.isPending && <LoadingLine label={t('common:state.loading')} />}
        {users.error && <EmptyState compact error icon="alert" title={errorMessage(users.error, t)} />}
        {users.data && (
          <Table
            rows={users.data.items}
            rowKey={(u) => u.id}
            caption={t('users.title')}
            columns={[
              { key: 'username', header: t('users.username'), render: (u) => <strong>{u.username}</strong> },
              { key: 'displayName', header: t('users.displayName'), render: (u) => u.displayName || '–' },
              { key: 'role', header: t('users.role'), render: (u) => <Badge tone={u.role === 'admin' ? 'accent' : 'neutral'}>{t(`users.roles.${u.role}`)}</Badge> },
              { key: 'access', header: t('users.access'), numeric: true, render: (u) => (u.role === 'admin' ? t('users.allPersons') : u.personAccess.length) },
              { key: 'login', header: t('users.lastLogin'), render: (u) => formatDateTime(u.lastLoginAt) },
              {
                key: 'actions',
                header: '',
                render: (u) => (
                  <span className="row">
                    {!u.isActive && <Badge tone="neutral">{t('users.inactive')}</Badge>}
                    <Button size="small" icon="pencil" onClick={() => setEditing(u)}>
                      {t('common:actions.edit')}
                    </Button>
                    {u.id !== me?.id && (
                      <Button size="small" variant="danger" icon="trash" onClick={() => setDeleting(u)}>
                        {t('common:actions.delete')}
                      </Button>
                    )}
                  </span>
                ),
              },
            ]}
          />
        )}
        <p className="tiny muted section-hint">{t('users.accessHint')}</p>
      </section>
      {editing && <UserDialog key={editing === 'new' ? 'new' : editing.id} user={editing === 'new' ? null : editing} open onClose={() => setEditing(null)} />}
      <Dialog
        open={deleting !== null}
        title={t('users.deleteTitle', { name: deleting?.username ?? '' })}
        onClose={() => setDeleting(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => deleting && remove.mutate(deleting)}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t('users.deleteText')}</p>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export default function SettingsPage() {
  const { t } = useTranslation('settings')
  const { isAdmin } = useAuth()
  const [params, setParams] = useSearchParams()
  const panels = allSettingsPanels().filter((p) => isAdmin || !p.adminOnly)
  const tabs = [
    { id: 'appearance', label: t('tabs.appearance') },
    { id: 'tokens', label: t('tabs.tokens') },
    ...(isAdmin ? [{ id: 'users', label: t('tabs.users') }] : []),
    ...panels.map((p) => ({ id: `module-${p.id}`, label: t(p.label) })),
  ]
  const active = tabs.some((tab) => tab.id === params.get('tab')) ? params.get('tab')! : 'appearance'
  const panel = panels.find((p) => `module-${p.id}` === active)
  useTheaContext({ module: 'settings', screen: active, personId: null, viewText: `${t('nav.title')} › ${tabs.find((tab) => tab.id === active)?.label ?? ''}` })

  return (
    <Page title={t('nav.title')}>
      <Tabs tabs={tabs} active={active} onChange={(id) => setParams({ tab: id }, { replace: true })} label={t('nav.title')} />
      <div className="settings-body" role="tabpanel">
        {active === 'appearance' && <AppearanceTab />}
        {active === 'tokens' && <TokensTab />}
        {active === 'users' && isAdmin && <UsersTab />}
        {panel && <panel.component />}
      </div>
    </Page>
  )
}
