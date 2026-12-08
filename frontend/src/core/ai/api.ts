/**
 * AI layer API (backend `app/core/ai`). Keys are write-only: reads only carry `keySet` + `keyHint` (last 4).
 * Query keys start with `['ai']`.
 */
import { api, unwrap, type Schemas } from '@/core/api'

export type AiPreview = Schemas['AiPreviewRead']
export type AiPreviewRequest = Schemas['AiPreviewRequest']
export type AiRunResult = Schemas['AiRunResult']
export type AiProvider = Schemas['AiProviderRead']
export type AiProviderCreate = Schemas['AiProviderCreate']
export type AiProviderUpdate = Schemas['AiProviderUpdate']
export type AiPreset = Schemas['AiPresetInfo']
export type AiPresetId = AiPreset['id']
export type AiSettings = Schemas['AiSettingsRead']
export type AiTaskStatus = Schemas['AiTaskStatus']
export type AiModelInfo = Schemas['AiModelInfo']
export type AiModelList = Schemas['AiModelList']
export type AiTestResult = Schemas['AiTestResult']
export type AiCheck = Schemas['AiCheckRead']
export type AiCheckStep = Schemas['AiCheckStepRead']
export type AiCheckPreview = Schemas['AiCheckPreview']
export type AiUsage = Schemas['AiUsageRead']
export type AiTask = AiTaskStatus['task']
export type AiReasoning = NonNullable<AiProvider['reasoning']>
export type AiCheckStepId = AiCheckStep['step']
/** Order of Einstellungen › KI › "Modell je Aufgabe" */
export const AI_TASKS: AiTask[] = ['thea', 'extract', 'vision', 'images', 'ocr', 'chat']
export const CHECK_STEPS: AiCheckStepId[] = ['reachable', 'answer', 'json', 'vision']

export const aiKeys = {
  all: ['ai'] as const,
  status: ['ai', 'status'] as const,
  providers: ['ai', 'providers'] as const,
  presets: ['ai', 'presets'] as const,
  settings: ['ai', 'settings'] as const,
  usage: ['ai', 'usage'] as const,
  models: (providerId: string) => ['ai', 'models', providerId] as const,
}

export const getAiStatus = () => unwrap(api.GET('/api/v1/ai/status'))
export const listProviders = () => unwrap(api.GET('/api/v1/ai/providers'))
export const listPresets = () => unwrap(api.GET('/api/v1/ai/presets'))
export const getAiSettings = () => unwrap(api.GET('/api/v1/ai/settings'))
export const updateAiSettings = (body: Schemas['AiSettingsUpdate']) => unwrap(api.PUT('/api/v1/ai/settings', { body }))
export const createProvider = (body: AiProviderCreate) => unwrap(api.POST('/api/v1/ai/providers', { body }))
export const updateProvider = (id: string, body: AiProviderUpdate) =>
  unwrap(api.PATCH('/api/v1/ai/providers/{provider_id}', { params: { path: { provider_id: id } }, body }))
export const deleteProvider = (id: string) =>
  unwrap(api.DELETE('/api/v1/ai/providers/{provider_id}', { params: { path: { provider_id: id } } }))
export const testProvider = (id: string) =>
  unwrap(api.POST('/api/v1/ai/providers/{provider_id}/test', { params: { path: { provider_id: id } } }))
export const modelsFor = (body: Schemas['AiModelsRequest']) => unwrap(api.POST('/api/v1/ai/models', { body }))
export const providerModels = (id: string) =>
  unwrap(api.GET('/api/v1/ai/providers/{provider_id}/models', { params: { path: { provider_id: id } } }))
/** Egress previews of the synthetic probes of "Modell prüfen" (cloud providers need them confirmed). */
export const checkPreview = (id: string, body: Schemas['AiCheckRequest']) =>
  unwrap(api.POST('/api/v1/ai/providers/{provider_id}/check/preview', { params: { path: { provider_id: id } }, body }))
/** Run "Modell prüfen" steps; the server merges them into the stored result. */
export const runCheck = (id: string, body: Schemas['AiCheckRun']) =>
  unwrap(api.POST('/api/v1/ai/providers/{provider_id}/check', { params: { path: { provider_id: id } }, body }))
export const listUsage = (limit = 50) => unwrap(api.GET('/api/v1/ai/usage', { params: { query: { limit } } }))

/** Generic egress preview (built in the browser, e.g. a slice basket). */
export const createPreview = (body: AiPreviewRequest) => unwrap(api.POST('/api/v1/ai/preview', { body }))
/** Execute a confirmed preview: the server sends exactly the stored payload. */
export const runPreview = (preview: Pick<AiPreview, 'id' | 'sha256'>) =>
  unwrap(api.POST('/api/v1/ai/run', { body: { previewId: preview.id, sha256: preview.sha256 } }))
