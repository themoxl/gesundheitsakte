/**
 * Provider dialog (Einstellungen › KI): choose a provider from the catalog like in Provider-Oberflaeche - LM Studio,
 * Ollama, own server (OpenAI-compatible), OpenAI, Azure OpenAI, Anthropic. The choice prefills address, key field,
 * parallel requests and API version; "Modelle laden" lists the server's models with their capabilities.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, Button, Checkbox, Dialog, Field, Icon, Input, Select } from '@/core/ui'
import { aiKeys, createProvider, modelsFor, updateProvider, type AiModelInfo, type AiModelList, type AiPreset, type AiPresetId, type AiProvider, type AiReasoning } from './api'
import { aiErrorMessage } from './errors'
import { ModelBadges, reasoningChoices } from './ModelBadges'

interface ProviderForm {
  preset: AiPresetId
  name: string
  nameTouched: boolean
  baseUrl: string
  apiVersion: string
  model: string
  visionModel: string
  supportsVision: boolean
  reasoning: AiReasoning | ''
  apiKey: string
  clearApiKey: boolean
  apiKeyEnv: string
  maxTokens: string
  timeoutSeconds: string
  parallelRequests: string
  enabled: boolean
  isDefault: boolean
}

/** Same rule as the server (`netpolicy.is_loopback`): only localhost and loopback addresses stay on this machine. */
export function isLoopback(url: string): boolean {
  try {
    const host = new URL(url.trim()).hostname.toLowerCase().replace(/^\[|\]$/g, '')
    if (host === 'localhost' || host === '::1') return true
    return /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)
  } catch {
    return false
  }
}

const LAN_SUFFIXES = ['.local', '.lan', '.home.arpa', '.internal', '.localdomain', '.ts.net', '.localhost']

/** Display twin of the server rule (`netpolicy.host_is_local`): loopback, private/link-local/CGNAT, LAN names. */
export function hostIsLocal(url: string): boolean {
  let host: string
  try {
    host = new URL(url.trim()).hostname.toLowerCase().replace(/^\[|\]$/g, '')
  } catch {
    return false
  }
  const v4 = host.match(/^(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/)
  if (v4) {
    const [a, b] = [Number(v4[1]), Number(v4[2])]
    return a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127)
  }
  if (host.includes(':')) return host === '::1' || /^f[cd]/.test(host) || /^fe[89ab]/.test(host)
  if (host === 'localhost' || !host.includes('.')) return true
  return LAN_SUFFIXES.some((suffix) => host.endsWith(suffix))
}

/** `scheme://host[:port]` without the default port - what a stored key is bound to. */
export function readableTarget(url: string): string | null {
  try {
    const parsed = new URL(url.trim())
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
    return `${parsed.protocol}//${parsed.host.toLowerCase()}`
  } catch {
    return null
  }
}

function initialForm(provider: AiProvider | null, presets: AiPreset[], firstProvider: boolean): ProviderForm {
  const presetId = ((provider?.preset as AiPresetId | undefined) ?? 'lmstudio') as AiPresetId
  const info = presets.find((p) => p.id === presetId)
  return {
    preset: presetId,
    name: provider?.name ?? info?.label ?? '',
    nameTouched: provider !== null,
    baseUrl: provider?.baseUrl ?? info?.defaultBaseUrl ?? '',
    apiVersion: provider?.apiVersion ?? info?.defaultApiVersion ?? '',
    model: provider?.model ?? info?.defaultModel ?? '',
    visionModel: provider?.visionModel ?? '',
    supportsVision: provider?.supportsVision ?? false,
    reasoning: provider?.reasoning ?? '',
    apiKey: '',
    clearApiKey: false,
    apiKeyEnv: '',
    maxTokens: String(provider?.maxTokens ?? 4096),
    timeoutSeconds: String(provider?.timeoutSeconds ?? 180),
    parallelRequests: String(provider?.parallelRequests ?? info?.parallelRequests ?? 1),
    enabled: provider?.enabled ?? true,
    isDefault: provider?.isDefault ?? firstProvider,
  }
}

function KeyLine({ provider }: { provider: AiProvider }) {
  const { t } = useTranslation('ai')
  if (!provider.keySet) return null
  if (provider.keySource === 'env') return <span>{t('settings.apiKeyEnv', { env: provider.keyEnv ?? '' })}</span>
  const parts = [provider.keyHint ? t('key.storedHint', { hint: provider.keyHint }) : t('key.stored')]
  if (provider.keyTarget) parts.push(provider.keyTarget)
  if (provider.keyProtection === 'dpapi') parts.push(t('key.dpapi'))
  return <span data-testid="key-line">{parts.join(' · ')}</span>
}

function AddressNote({ url, cloud }: { url: string; cloud: boolean }) {
  const { t } = useTranslation('ai')
  if (!url.trim()) return null
  let host = ''
  try {
    host = new URL(url.trim()).host
  } catch {
    return null
  }
  if (isLoopback(url)) return null
  const http = url.trim().toLowerCase().startsWith('http://')
  return (
    <div className="note-strip info" data-testid="address-note">
      <Icon name="info" />
      <p>
        {cloud ? t('address.cloud', { host }) : t('address.lan', { host })}
        {http ? ` ${t('address.unencrypted')}` : ''}
      </p>
    </div>
  )
}

function ModelList({
  list,
  selected,
  onPick,
}: {
  list: AiModelList
  selected: string
  onPick: (model: AiModelInfo) => void
}) {
  const { t } = useTranslation('ai')
  return (
    <div className="ai-model-list-wrap">
      <p className="tiny muted" role="status">
        {t('models.found', { count: list.models.length })}
        {' · '}
        {list.source ? t('models.source', { source: list.source }) : t('models.noWindow')}
        {list.hidden > 0 ? ` · ${t('models.hidden', { count: list.hidden })}` : ''}
      </p>
      <ul className="ai-model-list" aria-label={t('models.listLabel')}>
        {list.models.map((model) => (
          <li key={model.id}>
            <button type="button" className="ai-model-row" aria-pressed={selected === model.id} onClick={() => onPick(model)}>
              <span className="ai-model-name">
                <span className="mono">{model.id}</span>
                {model.details && <span className="tiny muted">{model.details}</span>}
              </span>
              <ModelBadges model={model} compact />
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function ProviderDialog({
  provider,
  presets,
  firstProvider,
  onClose,
  onSaved,
}: {
  provider: AiProvider | null
  presets: AiPreset[]
  firstProvider: boolean
  onClose: () => void
  onSaved?: () => void
}) {
  const { t } = useTranslation('ai')
  const queryClient = useQueryClient()
  const addressId = useId()
  const [form, setForm] = useState<ProviderForm>(() => initialForm(provider, presets, firstProvider))
  const [models, setModels] = useState<AiModelList | null>(null)
  const info = presets.find((p) => p.id === form.preset)
  const set = <K extends keyof ProviderForm>(key: K, value: ProviderForm[K]) => setForm((f) => ({ ...f, [key]: value }))
  const selectable = provider ? presets.filter((p) => p.kind === provider.kind) : presets
  const selectedModel = useMemo(() => models?.models.find((m) => m.id === form.model) ?? null, [models, form.model])
  const label = (p: AiPreset) => t(`presets.${p.id}.label`, { defaultValue: p.label })
  const fixed = info?.fixedBaseUrl ?? false
  const address = fixed ? (info?.defaultBaseUrl ?? '') : form.baseUrl || (info?.defaultBaseUrl ?? '')
  const keyRule = info?.key ?? 'none'
  const showKey = keyRule !== 'none' || (provider?.keySource === 'stored' && provider.keySet)
  const newTarget = readableTarget(address)
  const keyMoves = provider?.keySource === 'stored' && !!provider.keyTarget && !!newTarget && newTarget !== provider.keyTarget && !form.apiKey.trim()

  const choosePreset = (id: AiPresetId) => {
    const next = presets.find((p) => p.id === id)
    if (!next) return
    setForm((f) => ({
      ...f,
      preset: id,
      name: f.nameTouched ? f.name : next.label,
      baseUrl: next.fixedBaseUrl ? '' : (next.defaultBaseUrl ?? ''),
      apiVersion: next.defaultApiVersion ?? '',
      model: next.defaultModel || (provider ? f.model : ''),
      reasoning: next.reasoning ? f.reasoning : '',
      parallelRequests: String(next.parallelRequests),
    }))
    setModels(null)
    if (!next.fixedBaseUrl && !next.defaultBaseUrl) window.setTimeout(() => document.getElementById(addressId)?.focus(), 0)
  }

  const loadModels = useMutation({
    mutationFn: () =>
      modelsFor({
        preset: form.preset,
        baseUrl: fixed ? null : form.baseUrl.trim() || null,
        apiKey: form.apiKey.trim() || null,
        apiVersion: form.apiVersion.trim() || null,
        providerId: provider?.id ?? null,
      }),
    onSuccess: (result) => setModels(result),
  })

  const pick = (model: AiModelInfo) => {
    setForm((f) => ({
      ...f,
      model: model.id,
      supportsVision: model.vision === true ? true : model.vision === false && !f.visionModel ? false : f.supportsVision,
      reasoning: f.reasoning && !reasoningChoices(model).includes(f.reasoning) ? '' : f.reasoning,
    }))
  }

  const save = useMutation({
    mutationFn: () => {
      const common = {
        name: form.name.trim(),
        baseUrl: fixed ? null : form.baseUrl.trim() || null,
        model: form.model.trim(),
        visionModel: form.visionModel.trim() || null,
        supportsVision: form.supportsVision,
        apiKey: form.apiKey.trim() || null,
        apiKeyEnv: form.apiKeyEnv.trim() || null,
        maxTokens: Number(form.maxTokens) || 4096,
        timeoutSeconds: Number(form.timeoutSeconds) || 180,
        parallelRequests: Math.min(16, Math.max(1, Number(form.parallelRequests) || 1)),
        reasoning: info?.reasoning && form.reasoning ? form.reasoning : null,
        apiVersion: info?.apiVersion ? form.apiVersion.trim() || null : null,
        enabled: form.enabled,
        isDefault: form.isDefault,
        preset: form.preset,
      }
      return provider
        ? updateProvider(provider.id, { ...common, clearApiKey: form.clearApiKey })
        : createProvider(common)
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: aiKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      onSaved?.()
      onClose()
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }

  const reasoningOptions = reasoningChoices(selectedModel)
  const jitNote = selectedModel?.loaded === false ? selectedModel.note : null
  const visionPossible = info?.kind === 'openai_compatible' || info?.kind === 'azure'
  const location: 'local' | 'lan' | 'cloud' =
    info?.location === 'cloud' ? 'cloud' : !address || isLoopback(address) ? 'local' : hostIsLocal(address) ? 'lan' : 'cloud'

  return (
    <Dialog
      open
      width={720}
      title={provider ? t('settings.editTitle') : t('settings.createTitle')}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" type="submit" form="ai-provider-form" busy={save.isPending} disabled={!form.name.trim() || !form.model.trim()}>
            {t('common:actions.save')}
          </Button>
        </>
      }
    >
      <form id="ai-provider-form" onSubmit={submit} className="stack">
        <div className="field-row">
          <Field label={t('settings.preset')} hint={info ? t(`presets.${info.id}.hint`, { defaultValue: '' }) : undefined}>
            <Select value={form.preset} onChange={(e) => choosePreset(e.target.value as AiPresetId)} options={selectable.map((p) => ({ value: p.id, label: label(p) }))} />
          </Field>
          <Field label={t('settings.name')}>
            <Input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value, nameTouched: true }))} required maxLength={120} />
          </Field>
        </div>
        <p className="row wrap tiny">
          <Badge tone={location === 'cloud' ? 'info' : 'ok'}>{t(`location.${location}`)}</Badge>
          <span className="muted">{t(`location.${location}Hint`)}</span>
        </p>

        {fixed ? (
          <p className="tiny muted">{t('settings.fixedUrl', { url: info?.defaultBaseUrl ?? '' })}</p>
        ) : (
          <Field
            label={form.preset === 'azure' ? t('settings.endpoint') : t('settings.baseUrl')}
            hint={info?.defaultBaseUrl ? t('settings.baseUrlDefault', { url: info.defaultBaseUrl }) : t('settings.baseUrlRequired', { placeholder: info?.placeholder ?? '' })}
          >
            <Input id={addressId} value={form.baseUrl} onChange={(e) => set('baseUrl', e.target.value)} inputMode="url" placeholder={info?.placeholder} />
          </Field>
        )}
        {!fixed && <AddressNote url={address} cloud={location === 'cloud'} />}
        {info?.apiVersion && (
          <Field label={t('settings.apiVersion')} hint={t('settings.apiVersionHint')}>
            <Input value={form.apiVersion} onChange={(e) => set('apiVersion', e.target.value)} placeholder={info.defaultApiVersion ?? ''} maxLength={40} />
          </Field>
        )}

        {showKey && (
          <Field
            label={t('settings.apiKey')}
            hint={
              <>
                {provider && <KeyLine provider={provider} />}
                {provider?.keySet ? ' · ' : ''}
                {keyRule === 'required'
                  ? t('key.required', { name: label(info as AiPreset), target: newTarget ?? '' })
                  : t('key.optional')}
              </>
            }
          >
            <Input
              type="password"
              autoComplete="off"
              value={form.apiKey}
              onChange={(e) => set('apiKey', e.target.value)}
              placeholder={provider?.keySet ? t('key.replace') : t('key.paste')}
              maxLength={2048}
            />
          </Field>
        )}
        {keyMoves && (
          <div className="note-strip info" data-testid="key-moves">
            <Icon name="key" />
            <p>{t('key.moves', { old: provider?.keyTarget ?? '', target: newTarget ?? '' })}</p>
          </div>
        )}
        {provider?.keySource === 'stored' && provider.keySet && (
          <Checkbox label={t('settings.apiKeyClear')} checked={form.clearApiKey} onChange={(e) => set('clearApiKey', e.target.checked)} />
        )}

        <div>
          <Button size="small" icon="refresh" busy={loadModels.isPending} onClick={() => loadModels.mutate()}>
            {t('settings.listModels')}
          </Button>
          {loadModels.error && <p className="field-error">{aiErrorMessage(loadModels.error, t)}</p>}
          {models && <ModelList list={models} selected={form.model} onPick={pick} />}
          {!models && info && info.suggestedModels.length > 0 && (
            <div className="ai-models">
              {info.suggestedModels.map((id) => (
                <button type="button" key={id} className="ai-model-chip" aria-pressed={form.model === id} onClick={() => set('model', id)}>
                  {id}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="field-row">
          <Field label={form.preset === 'azure' ? t('settings.deployment') : t('settings.model')} hint={jitNote ?? undefined}>
            <Input value={form.model} onChange={(e) => set('model', e.target.value)} required maxLength={120} list="ai-model-suggestions" />
          </Field>
          <Field label={t('settings.visionModel')} hint={t('settings.visionModelHint')}>
            <Input value={form.visionModel} onChange={(e) => set('visionModel', e.target.value)} maxLength={120} list="ai-model-suggestions" />
          </Field>
        </div>
        <datalist id="ai-model-suggestions">
          {(models?.models.map((m) => m.id) ?? info?.suggestedModels ?? []).map((id) => (
            <option key={id} value={id} />
          ))}
        </datalist>
        {selectedModel && (
          <p className="row wrap tiny" data-testid="selected-model">
            <span className="muted">{t('models.selected')}</span> <ModelBadges model={selectedModel} />
          </p>
        )}
        {visionPossible && (
          <Checkbox label={t('settings.supportsVision')} checked={form.supportsVision} onChange={(e) => set('supportsVision', e.target.checked)} />
        )}

        {info?.reasoning && (
          <Field label={t('settings.reasoning')} hint={selectedModel?.reasoning?.length ? t('settings.reasoningKnown', { options: selectedModel.reasoning.join(', ') }) : t('settings.reasoningHint')}>
            <Select
              value={form.reasoning}
              onChange={(e) => set('reasoning', e.target.value as AiReasoning | '')}
              placeholder={t('reasoning.auto')}
              options={reasoningOptions.map((value) => ({ value, label: t(`reasoning.${value}`) }))}
            />
          </Field>
        )}

        <div className="field-row3">
          <Field label={t('settings.parallel')} hint={t('settings.parallelHint', { preset: info ? label(info) : '', count: info?.parallelRequests ?? 1 })}>
            <Input type="number" min={1} max={16} value={form.parallelRequests} onChange={(e) => set('parallelRequests', e.target.value)} />
          </Field>
          <Field label={t('settings.maxTokens')}>
            <Input type="number" min={64} max={128000} value={form.maxTokens} onChange={(e) => set('maxTokens', e.target.value)} />
          </Field>
          <Field label={info?.streaming ? t('settings.idleTimeout') : t('settings.timeout')} hint={info?.streaming ? t('settings.idleTimeoutHint') : undefined}>
            <Input type="number" min={5} max={900} value={form.timeoutSeconds} onChange={(e) => set('timeoutSeconds', e.target.value)} />
          </Field>
        </div>
        <Field label={t('settings.apiKeyEnvName')} hint={info ? t('settings.apiKeyEnv', { env: info.keyEnv }) : undefined}>
          <Input value={form.apiKeyEnv} onChange={(e) => set('apiKeyEnv', e.target.value.toUpperCase())} pattern="^[A-Z][A-Z0-9_]*$" />
        </Field>
        <div className="row wrap">
          <Checkbox label={t('settings.enabled')} checked={form.enabled} onChange={(e) => set('enabled', e.target.checked)} />
          <Checkbox label={t('settings.isDefault')} checked={form.isDefault} onChange={(e) => set('isDefault', e.target.checked)} />
        </div>
        {save.error && <p className="field-error">{aiErrorMessage(save.error, t)}</p>}
      </form>
    </Dialog>
  )
}
