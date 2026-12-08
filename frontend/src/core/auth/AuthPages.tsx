import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { Button, Field, Icon, Input, Panel } from '@/core/ui'
import { useAuth } from './AuthProvider'

function AuthCard({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  const { t } = useTranslation()
  return (
    <div className="auth-screen">
      <div className="auth-card">
        <div className="brand-row">
          <Icon name="brand" />
          <strong>{t('common:appName')}</strong>
        </div>
        <Panel title={title}>
          <p className="muted small auth-subtitle">
            {subtitle}
          </p>
          {children}
        </Panel>
      </div>
    </div>
  )
}

export function SetupPage() {
  const { t } = useTranslation('auth')
  const auth = useAuth()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const mutation = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/auth/setup', { body: { username, password, displayName } })),
    onSuccess: async () => {
      await auth.refresh()
      navigate('/', { replace: true })
    },
  })
  if (!auth.loading && !auth.needsSetup) return <Navigate to="/" replace />
  const mismatch = repeat.length > 0 && repeat !== password
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!mismatch) mutation.mutate()
  }
  return (
    <AuthCard title={t('setup.title')} subtitle={t('setup.subtitle')}>
      <form onSubmit={submit}>
        <Field label={t('fields.username')}>
          <Input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
        </Field>
        <Field label={t('fields.displayName')}>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </Field>
        <Field label={t('fields.password')} hint={t('fields.passwordHint')}>
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" minLength={8} required />
        </Field>
        <Field label={t('fields.repeat')} error={mismatch ? t('fields.mismatch') : undefined}>
          <Input type="password" value={repeat} onChange={(e) => setRepeat(e.target.value)} autoComplete="new-password" required />
        </Field>
        {mutation.error && <p className="field-error">{errorMessage(mutation.error, t)}</p>}
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('setup.submit')}
        </Button>
      </form>
    </AuthCard>
  )
}

export function LoginPage() {
  const { t } = useTranslation('auth')
  const auth = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const mutation = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/auth/login', { body: { username, password } })),
    onSuccess: async () => {
      await auth.refresh()
      const from = (location.state as { from?: string } | null)?.from
      navigate(from && from !== '/login' ? from : '/', { replace: true })
    },
  })
  if (!auth.loading && auth.needsSetup) return <Navigate to="/setup" replace />
  if (!auth.loading && auth.authenticated) return <Navigate to="/" replace />
  return (
    <AuthCard title={t('login.title')} subtitle={t('login.subtitle')}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          mutation.mutate()
        }}
      >
        <Field label={t('fields.username')}>
          <Input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
        </Field>
        <Field label={t('fields.password')}>
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        </Field>
        {mutation.error && <p className="field-error">{errorMessage(mutation.error, t)}</p>}
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('login.submit')}
        </Button>
      </form>
    </AuthCard>
  )
}
