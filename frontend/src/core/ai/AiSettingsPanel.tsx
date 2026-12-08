/**
 * Einstellungen › KI at Provider-Oberflaeche level: providers from the catalog (LM Studio, Ollama, own server, OpenAI,
 * Azure OpenAI, Anthropic) with address, key, model list with capabilities, parallel requests and reasoning;
 * connection test; "Modell prüfen"; model per task with vision warnings; "Nur lokal" globally and per person; usage
 * log without content. Members see the configuration read-only.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatBytes, formatDateTime, formatNumber } from '@/core/format'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Checkbox, Dialog, EmptyState, LoadingLine, Table, useToast } from '@/core/ui'
import {
  aiKeys,
  deleteProvider,
  getAiSettings,
  listPresets,
  listProviders,
  listUsage,
  testProvider,
  updateAiSettings,
  type AiPreset,
  type AiProvider,
  type AiTask,
  type AiTestResult,
} from './api'
import { aiErrorMessage } from './errors'
import { ModelBadges } from './ModelBadges'
import { ModelCheck } from './ModelCheck'
import { ProviderDialog } from './ProviderDialog'
import { TaskAssignment } from './TaskAssignment'
import './ai.css'

function KeyStatus({ provider }: { provider: AiProvider }) {
  const { t } = useTranslation('ai')
  if (!provider.keySet) return <span>{t('settings.apiKeyMissing')}</span>
  if (provider.keySource === 'env') return <span>{t('settings.apiKeyEnv', { env: provider.keyEnv ?? '' })}</span>
  return <span>{provider.keyHint ? t('settings.apiKeySet', { hint: provider.keyHint }) : t('settings.apiKeySetNoHint')}</span>
}

function TestResult({ provider, result }: { provider: AiProvider; result: AiTestResult }) {
  const { t } = useTranslation('ai')
  if (!result.ok) return <span>{t('settings.testFailed', { message: result.message ?? result.code ?? '' })}</span>
  const model = result.models.find((m) => m.id === provider.model)
  return (
    <span className="ai-test-line">
      {result.modelFound === false ? t('settings.testModelMissing', { model: provider.model }) : t('settings.testOk', { count: result.models.length })}
      {result.source ? ` · ${t('models.source', { source: result.source })}` : result.models.length > 0 ? ` · ${t('models.noWindow')}` : ''}
      {model && <ModelBadges model={model} />}
      {model?.loaded === false && model.note && <span className="tiny muted">{model.note}</span>}
    </span>
  )
}

function ProviderItem({
  provider,
  preset,
  isAdmin,
  onEdit,
  onDelete,
}: {
  provider: AiProvider
  preset: AiPreset | undefined
  isAdmin: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation('ai')
  const queryClient = useQueryClient()
  const [result, setResult] = useState<AiTestResult | null>(null)
  const [checking, setChecking] = useState(provider.check != null)
  const test = useMutation({
    mutationFn: () => testProvider(provider.id),
    onSuccess: async (data) => {
      setResult(data)
      await queryClient.invalidateQueries({ queryKey: aiKeys.providers })
    },
  })
  const presetLabel = preset ? t(`presets.${preset.id}.label`, { defaultValue: preset.label }) : provider.kind
  return (
    <li className="ai-provider" data-enabled={provider.enabled} data-testid={`ai-provider-${provider.id}`}>
      <div>
        <div className="ai-provider-title">
          <strong>{provider.name}</strong>
          <Badge tone={provider.isLocal ? 'ok' : 'info'}>{provider.isLocal ? t('settings.localBadge') : t('settings.cloudBadge')}</Badge>
          {provider.isLocal && provider.leavesMachine && <Badge tone="neutral">{t('location.lan')}</Badge>}
          {provider.unencrypted && <Badge tone="neutral">{t('address.httpBadge')}</Badge>}
          {provider.visionEffective && <Badge tone="info">{t('models.vision')}</Badge>}
          {provider.isDefault && <Badge tone="accent">{t('settings.default')}</Badge>}
          {!provider.enabled && <Badge tone="neutral">{t('settings.disabled')}</Badge>}
        </div>
        <div className="ai-provider-meta">
          <span>{presetLabel}</span>
          <span className="mono">{provider.model}</span>
          {provider.visionModel && <span className="mono">{provider.visionModel}</span>}
          {provider.baseUrl && <span>{provider.baseUrl}</span>}
          <KeyStatus provider={provider} />
          <span>{t('settings.parallelShort', { count: provider.parallelRequests })}</span>
          {provider.reasoning && <span>{t('settings.reasoningShort', { mode: t(`reasoning.${provider.reasoning}`) })}</span>}
          {provider.lastTestAt && (
            <span>
              {t('settings.lastTest')}: {formatDateTime(provider.lastTestAt)} · {provider.lastTestOk ? t('settings.ok') : t('settings.error')}
            </span>
          )}
        </div>
      </div>
      {isAdmin && (
        <div className="ai-provider-actions">
          <Button size="small" icon="refresh" busy={test.isPending} onClick={() => test.mutate()}>
            {t('settings.test')}
          </Button>
          <Button size="small" icon="activity" aria-expanded={checking} onClick={() => setChecking((v) => !v)}>
            {t('check.title')}
          </Button>
          <Button size="small" icon="pencil" onClick={onEdit}>
            {t('settings.edit')}
          </Button>
          <Button size="small" variant="danger" icon="trash" onClick={onDelete}>
            {t('settings.delete')}
          </Button>
        </div>
      )}
      {(result || test.error) && (
        <p className="ai-test-result" role="status">
          {test.error ? aiErrorMessage(test.error, t) : result ? <TestResult provider={provider} result={result} /> : null}
        </p>
      )}
      {isAdmin && checking && (
        <div className="ai-test-result">
          <ModelCheck provider={provider} />
        </div>
      )}
    </li>
  )
}

function UsageLog() {
  const { t } = useTranslation('ai')
  const usage = useQuery({ queryKey: aiKeys.usage, queryFn: () => listUsage(50) })
  if (usage.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (usage.error) return <p className="field-error">{aiErrorMessage(usage.error, t)}</p>
  return (
    <Table
      dense
      caption={t('settings.usage')}
      rows={usage.data?.items ?? []}
      rowKey={(u) => u.id}
      empty={<p className="muted small">{t('settings.usageEmpty')}</p>}
      columns={[
        { key: 'when', header: t('settings.when'), render: (u) => formatDateTime(u.createdAt) },
        { key: 'provider', header: t('settings.providers'), render: (u) => `${u.providerName} · ${u.model}` },
        { key: 'operation', header: t('settings.operation'), render: (u) => u.operation },
        { key: 'purpose', header: t('settings.purpose'), render: (u) => u.purpose || '–' },
        { key: 'size', header: t('settings.size'), numeric: true, render: (u) => `${formatBytes(u.bytesOut)} / ${formatBytes(u.bytesIn)}` },
        {
          key: 'tokens',
          header: t('settings.tokens'),
          numeric: true,
          render: (u) => (u.inputTokens === null && u.outputTokens === null ? '–' : `${formatNumber(u.inputTokens)} / ${formatNumber(u.outputTokens)}`),
        },
        { key: 'duration', header: t('settings.duration'), numeric: true, render: (u) => `${formatNumber(u.durationMs / 1000, 1)} s` },
        {
          key: 'status',
          header: t('settings.status'),
          render: (u) => <Badge tone={u.status === 'ok' ? 'ok' : 'info'}>{u.status === 'ok' ? t('settings.ok') : u.errorCode ?? t('settings.error')}</Badge>,
        },
      ]}
    />
  )
}

export default function AiSettingsPanel() {
  const { t } = useTranslation('ai')
  const toast = useToast()
  const queryClient = useQueryClient()
  const { isAdmin } = useAuth()
  const { persons } = useActivePerson()
  const [editing, setEditing] = useState<AiProvider | 'new' | null>(null)
  const [deleting, setDeleting] = useState<AiProvider | null>(null)
  useTheaContext({ module: 'ai', screen: 'settings', personId: null, viewText: `${t('settings:nav.title', { defaultValue: 'Einstellungen' })} › ${t('settings.title')}` })

  const providers = useQuery({ queryKey: aiKeys.providers, queryFn: listProviders })
  const presets = useQuery({ queryKey: aiKeys.presets, queryFn: listPresets, staleTime: Infinity })
  const settings = useQuery({ queryKey: aiKeys.settings, queryFn: getAiSettings })

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: aiKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const saveSettings = useMutation({
    mutationFn: updateAiSettings,
    onSuccess: async () => {
      await refresh()
      toast(t('common:state.saved'))
    },
  })
  const remove = useMutation({
    mutationFn: (provider: AiProvider) => deleteProvider(provider.id),
    onSuccess: async () => {
      setDeleting(null)
      await refresh()
      toast(t('common:state.deleted'))
    },
  })
  const personLocalOnly = useMutation({
    mutationFn: ({ id, localOnly }: { id: string; localOnly: boolean }) =>
      unwrap(api.PATCH('/api/v1/persons/{person_id}', { params: { path: { person_id: id } }, body: { localOnly } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['persons'] })
      await refresh()
    },
  })

  const list = Array.isArray(providers.data) ? providers.data : []
  const presetList = Array.isArray(presets.data) ? presets.data : []
  const taskValues = settings.data?.taskProviders
  const setTask = (task: AiTask, providerId: string) =>
    saveSettings.mutate({ taskProviders: { ...(taskValues ?? {}), [task]: providerId || null } })

  return (
    <div className="ai-settings">
      <section className="settings-section">
        <div className="note-strip ki">
          <p>{t('settings.intro')}</p>
        </div>
        {!isAdmin && <p className="tiny muted section-hint">{t('settings.adminOnly')}</p>}
      </section>

      <section className="settings-section" aria-labelledby="ai-providers-title">
        <div className="toolbar">
          <h3 id="ai-providers-title">{t('settings.providers')}</h3>
          {isAdmin && (
            <Button variant="primary" icon="plus" onClick={() => setEditing('new')} disabled={presetList.length === 0}>
              {t('settings.addProvider')}
            </Button>
          )}
        </div>
        <p className="tiny muted section-hint">{t('settings.providersHint')}</p>
        {providers.isPending && <LoadingLine label={t('common:state.loading')} />}
        {providers.error && <p className="field-error">{aiErrorMessage(providers.error, t)}</p>}
        {providers.data && list.length === 0 && (
          <EmptyState
            compact
            icon="sparkle"
            title={t('settings.noProviders')}
            text={t('settings.noProvidersHint')}
            action={
              isAdmin ? (
                <Button variant="primary" icon="plus" onClick={() => setEditing('new')} disabled={presetList.length === 0}>
                  {t('settings.addProvider')}
                </Button>
              ) : undefined
            }
          />
        )}
        <ul className="ai-provider-list">
          {list.map((provider) => (
            <ProviderItem
              key={provider.id}
              provider={provider}
              preset={presetList.find((p) => p.id === provider.preset)}
              isAdmin={isAdmin}
              onEdit={() => setEditing(provider)}
              onDelete={() => setDeleting(provider)}
            />
          ))}
        </ul>
      </section>

      <section className="settings-section" aria-labelledby="ai-tasks-title">
        <h3 id="ai-tasks-title">{t('settings.tasks')}</h3>
        <p className="tiny muted section-hint">{t('settings.tasksHint')}</p>
        <TaskAssignment
          settings={settings.data}
          providers={list}
          isAdmin={isAdmin}
          busy={saveSettings.isPending}
          onChange={setTask}
          onVisionOcr={(value) => saveSettings.mutate({ visionOcr: value })}
        />
        <p className="tiny muted section-hint">{t('settings.visionOcrHint')}</p>
        {saveSettings.error && <p className="field-error">{aiErrorMessage(saveSettings.error, t)}</p>}
      </section>

      <section className="settings-section" aria-labelledby="ai-local-only-title">
        <h3 id="ai-local-only-title">{t('settings.localOnly')}</h3>
        <Checkbox
          label={t('settings.localOnlyGlobal')}
          checked={settings.data?.localOnly ?? true}
          disabled={!isAdmin || !settings.data || saveSettings.isPending}
          onChange={(e) => saveSettings.mutate({ localOnly: e.target.checked })}
        />
        <p className="tiny muted section-hint">{t('settings.localOnlyGlobalHint')}</p>
        {persons.length > 0 && (
          <>
            <h4>{t('settings.localOnlyPersons')}</h4>
            <p className="tiny muted section-hint">{t('settings.localOnlyPersonsHint')}</p>
            <ul className="ai-person-list">
              {persons.map((person) => (
                <li key={person.id}>
                  <Checkbox
                    label={person.displayName}
                    checked={person.localOnly}
                    disabled={!person.canWrite || personLocalOnly.isPending}
                    onChange={(e) => personLocalOnly.mutate({ id: person.id, localOnly: e.target.checked })}
                  />
                </li>
              ))}
            </ul>
            {personLocalOnly.error && <p className="field-error">{aiErrorMessage(personLocalOnly.error, t)}</p>}
          </>
        )}
      </section>

      {isAdmin && (
        <section className="settings-section" aria-labelledby="ai-usage-title">
          <h3 id="ai-usage-title">{t('settings.usage')}</h3>
          <p className="tiny muted section-hint">{t('settings.usageHint')}</p>
          <UsageLog />
        </section>
      )}

      {editing && (
        <ProviderDialog
          key={editing === 'new' ? 'new' : editing.id}
          provider={editing === 'new' ? null : editing}
          presets={presetList}
          firstProvider={list.length === 0}
          onClose={() => setEditing(null)}
          onSaved={() => toast(t('common:state.saved'))}
        />
      )}
      <Dialog
        open={deleting !== null}
        title={t('settings.deleteTitle', { name: deleting?.name ?? '' })}
        onClose={() => setDeleting(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => deleting && remove.mutate(deleting)}>
              {t('settings.delete')}
            </Button>
          </>
        }
      >
        <p>{t('settings.deleteText')}</p>
        {remove.error && <p className="field-error">{aiErrorMessage(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}
