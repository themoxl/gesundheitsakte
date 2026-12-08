import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeHandler } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { formatContext, reasoningChoices } from './ModelBadges'

const provider = {
  id: 'prov1',
  name: 'LM Studio Test',
  kind: 'openai_compatible',
  preset: 'lmstudio',
  baseUrl: 'http://127.0.0.1:1234',
  model: 'local-model',
  visionModel: null,
  supportsVision: false,
  visionEffective: false,
  isLocal: true,
  leavesMachine: false,
  unencrypted: false,
  enabled: true,
  isDefault: true,
  maxTokens: 4096,
  timeoutSeconds: 180,
  parallelRequests: 1,
  reasoning: null,
  apiVersion: null,
  keySet: false,
  keySource: null,
  keyHint: null,
  keyEnv: 'GA_OPENAI_COMPATIBLE_API_KEY',
  keyTarget: null,
  keyProtection: null,
  lastTestAt: null,
  lastTestOk: null,
  check: null,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}
const cloud = {
  ...provider,
  id: 'prov2',
  name: 'Claude',
  kind: 'anthropic',
  preset: 'anthropic',
  baseUrl: null,
  model: 'claude-sonnet-5-5',
  isLocal: false,
  leavesMachine: true,
  visionEffective: true,
  isDefault: false,
  parallelRequests: 4,
  keySet: true,
  keySource: 'stored',
  keyHint: '1234',
  keyTarget: 'https://api.anthropic.com',
  keyProtection: 'dpapi',
}
const vision = { ...provider, id: 'prov3', name: 'Bild lokal', model: 'vision-model', supportsVision: true, visionEffective: true, isDefault: false }

function preset(id: string, extra: Record<string, unknown>) {
  return {
    id,
    kind: 'openai_compatible',
    label: id,
    defaultBaseUrl: null,
    placeholder: '',
    fixedBaseUrl: false,
    key: 'none',
    keyHeader: 'bearer',
    keyEnv: 'GA_OPENAI_COMPATIBLE_API_KEY',
    maxTokensField: 'max_tokens',
    location: 'local',
    parallelRequests: 1,
    reasoning: true,
    streaming: true,
    apiVersion: false,
    defaultApiVersion: null,
    defaultModel: '',
    suggestedModels: [],
    ...extra,
  }
}
const presets = [
  preset('lmstudio', { label: 'LM Studio', defaultBaseUrl: 'http://127.0.0.1:1234', placeholder: 'http://127.0.0.1:1234' }),
  preset('ollama', { label: 'Ollama', defaultBaseUrl: 'http://127.0.0.1:11434', placeholder: 'http://127.0.0.1:11434' }),
  preset('custom', { label: 'Eigener Server (OpenAI-kompatibel)', placeholder: 'http://mein-server:8000/v1', key: 'optional', location: 'depends' }),
  preset('openai', {
    kind: 'openai', label: 'OpenAI', defaultBaseUrl: 'https://api.openai.com/v1', fixedBaseUrl: true, key: 'required',
    keyEnv: 'GA_OPENAI_API_KEY', maxTokensField: 'max_completion_tokens', location: 'cloud', parallelRequests: 4, streaming: false,
  }),
  preset('azure', {
    kind: 'azure', label: 'Azure OpenAI', placeholder: 'https://<ressource>.openai.azure.com', key: 'required', keyHeader: 'api-key',
    keyEnv: 'GA_AZURE_OPENAI_API_KEY', location: 'cloud', parallelRequests: 4, streaming: false, apiVersion: true, defaultApiVersion: '2024-10-21',
  }),
  preset('anthropic', {
    kind: 'anthropic', label: 'Anthropic (Claude)', defaultBaseUrl: 'https://api.anthropic.com/v1', fixedBaseUrl: true, key: 'required',
    keyHeader: 'x-api-key', keyEnv: 'GA_ANTHROPIC_API_KEY', location: 'cloud', parallelRequests: 4, reasoning: false, streaming: false,
    defaultModel: 'claude-sonnet-5-5', suggestedModels: ['claude-sonnet-5-5', 'claude-opus-5-5', 'claude-haiku-5-5'],
  }),
]
const tasks = ['thea', 'extract', 'vision', 'images', 'ocr', 'chat'].map((task) => ({
  task,
  needsVision: ['vision', 'images', 'ocr'].includes(task),
  localOnly: task === 'ocr',
  providerId: null,
  effectiveId: 'prov1',
  warning: null,
}))
const settings = {
  localOnly: true,
  taskProviders: { thea: null, extract: null, vision: null, images: null, ocr: null, chat: null },
  effective: { thea: 'prov1', extract: 'prov1', vision: 'prov3', images: 'prov3', ocr: 'prov3', chat: 'prov1' },
  tasks,
  visionOcr: false,
}
const lmModels = {
  source: 'LM Studio /api/v1/models',
  note: null,
  hidden: 1,
  models: [
    { id: 'test/vision-chat-8b', displayName: 'Vision Chat 8B', type: 'llm', vision: true, tools: true, thinking: true, reasoning: ['off', 'on'], reasoningDefault: 'on', loaded: true, contextLength: 32768, maxContextLength: 131072, outputLimit: null, parallel: 4, details: '8B · Q4_K_M', note: null },
    { id: 'test/text-4b', displayName: 'Text 4B', type: 'llm', vision: false, tools: false, thinking: true, reasoning: ['off', 'low', 'medium', 'high'], reasoningDefault: 'medium', loaded: false, contextLength: null, maxContextLength: 40960, outputLimit: null, parallel: null, details: '4B', note: 'Nicht geladen – LM Studio lädt es beim ersten Aufruf selbst (JIT).' },
  ],
}

function fake(overrides: Record<string, FakeHandler> = {}) {
  return installFakeApi({
    'GET /api/v1/ai/providers': () => [provider, cloud, vision],
    'GET /api/v1/ai/presets': () => presets,
    'GET /api/v1/ai/settings': () => settings,
    'PUT /api/v1/ai/settings': (call) => ({ ...settings, ...(call.body as object) }),
    'GET /api/v1/ai/usage': () => ({
      items: [
        { id: 'u1', createdAt: '2026-03-12T10:00:00Z', providerId: 'prov1', providerKind: 'openai_compatible', providerName: 'LM Studio Test', isLocal: true, model: 'local-model', operation: 'extract', purpose: 'extract', status: 'ok', errorCode: null, durationMs: 2300, bytesOut: 2048, bytesIn: 512, inputTokens: 100, outputTokens: 20 },
      ],
      total: 1,
    }),
    'POST /api/v1/ai/providers/prov1/test': () => ({
      ok: true, code: null, message: null, source: 'LM Studio /api/v1/models', note: null, hidden: 0, durationMs: 12,
      models: [{ ...lmModels.models[0], id: 'local-model' }], modelFound: true, modelLoaded: true,
    }),
    'POST /api/v1/ai/providers': (call) => ({ ...provider, ...(call.body as object), id: 'prov9' }),
    'POST /api/v1/ai/models': () => lmModels,
    'PATCH /api/v1/persons/p1': (call) => ({ localOnly: (call.body as { localOnly: boolean }).localOnly }),
    ...overrides,
  })
}

async function openPanel() {
  renderApp('/settings?tab=module-ai')
  return screen.findByTestId('ai-provider-prov1', {}, { timeout: 10000 })
}

async function openDialog() {
  await openPanel()
  const add = screen.getAllByRole('button', { name: 'Anbieter hinzufügen' })[0]
  await waitFor(() => expect(add).toBeEnabled())
  fireEvent.click(add)
  return screen.findByRole('dialog')
}

describe('helpers', () => {
  it('formats context windows and reasoning choices', () => {
    expect(formatContext(32768)).toBe('32k')
    expect(formatContext(131072)).toBe('128k')
    expect(formatContext(200000)).toBe('200k')
    expect(formatContext(1_000_000)).toBe('1M')
    expect(formatContext(512)).toBe('512')
    expect(reasoningChoices({ id: 'x', reasoning: ['off', 'on'] } as never)).toEqual(['off', 'on'])
    expect(reasoningChoices({ id: 'x', reasoning: ['none', 'low', 'high'] } as never)).toEqual(['off', 'low', 'high'])
    expect(reasoningChoices(null)).toEqual(['off', 'low', 'medium', 'high'])
  })
})

describe('AI settings panel', () => {
  it('lists providers without keys, tests the connection with model badges and switches Nur lokal', async () => {
    const api = fake()
    const item = await openPanel()
    expect(within(item).getByText('lokal')).toBeInTheDocument()
    expect(screen.getByText('gesetzt · …1234')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('sk-')
    fireEvent.click(within(item).getByRole('button', { name: /Verbindung testen/ }))
    const status = await within(item).findByRole('status')
    expect(status.textContent).toContain('Verbindung steht · 1 Modelle')
    expect(within(status).getByText('geladen')).toBeInTheDocument()
    expect(within(status).getByText('Kontext 32k')).toBeInTheDocument()
    expect(within(status).getByText('Bild')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Nur lokal für alle'))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/ai/settings')?.body).toEqual({ localOnly: false }))
    fireEvent.click(screen.getByLabelText('Demo Kind'))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PATCH')?.body).toEqual({ localOnly: true }))
    expect(screen.getByText('LM Studio Test · local-model')).toBeInTheDocument() // usage log row
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'ai')).toBe(true), { timeout: 10000 })
  })

  it('prefills address, key, parallel requests and API version from the provider choice', async () => {
    fake()
    const dialog = await openDialog()
    const choice = within(dialog).getByLabelText('Anbieter') as HTMLSelectElement
    expect([...choice.options].map((o) => o.textContent)).toEqual([
      'LM Studio', 'Ollama', 'Eigener Server (OpenAI-kompatibel)', 'OpenAI', 'Azure OpenAI', 'Anthropic (Claude)',
    ])
    const address = () => within(dialog).getByLabelText('Basisadresse') as HTMLInputElement
    const parallel = () => within(dialog).getByLabelText('Gleichzeitige Anfragen') as HTMLInputElement
    expect(address().value).toBe('http://127.0.0.1:1234')
    expect(parallel().value).toBe('1')
    expect(within(dialog).queryByLabelText('API-Schlüssel')).toBeNull() // LM Studio needs no key
    expect((within(dialog).getByLabelText('Name') as HTMLInputElement).value).toBe('LM Studio')
    expect(within(dialog).getByLabelText('Abbruch ohne Lebenszeichen (s)')).toBeInTheDocument()

    fireEvent.change(choice, { target: { value: 'ollama' } })
    expect(address().value).toBe('http://127.0.0.1:11434')
    expect((within(dialog).getByLabelText('Name') as HTMLInputElement).value).toBe('Ollama')

    fireEvent.change(choice, { target: { value: 'custom' } })
    expect(address().value).toBe('')
    expect(address().placeholder).toBe('http://mein-server:8000/v1')
    expect(within(dialog).getByLabelText('API-Schlüssel')).toBeInTheDocument()
    expect(within(dialog).getByText(/Nur nötig, wenn der Server einen verlangt/)).toBeInTheDocument()
    fireEvent.change(address(), { target: { value: 'http://192.168.178.20:8000/v1' } })
    expect(within(dialog).getByTestId('address-note').textContent).toContain('192.168.178.20:8000')
    expect(within(dialog).getByTestId('address-note').textContent).toContain('unverschlüsselt')
    expect(within(dialog).getByText('anderer Rechner im Netz')).toBeInTheDocument()

    fireEvent.change(choice, { target: { value: 'openai' } })
    expect(within(dialog).getByText(/Feste Adresse des Anbieters: https:\/\/api.openai.com\/v1/)).toBeInTheDocument()
    expect(parallel().value).toBe('4')
    expect(within(dialog).getByText(/Für OpenAI ist ein API-Schlüssel nötig/)).toBeInTheDocument()
    expect(within(dialog).getByText('Cloud · verlässt dein Netz')).toBeInTheDocument()

    fireEvent.change(choice, { target: { value: 'azure' } })
    expect((within(dialog).getByLabelText('Endpunkt') as HTMLInputElement).value).toBe('')
    expect((within(dialog).getByLabelText('API-Version') as HTMLInputElement).value).toBe('2024-10-21')
    expect(within(dialog).getByLabelText('Bereitstellung')).toBeInTheDocument()

    fireEvent.change(choice, { target: { value: 'anthropic' } })
    expect(within(dialog).queryByLabelText('Denken')).toBeNull() // no reasoning setting for Anthropic
    expect((within(dialog).getByLabelText('Modell') as HTMLInputElement).value).toBe('claude-sonnet-5-5')
  })

  it('creates a cloud provider with a write-only key', async () => {
    const api = fake()
    const dialog = await openDialog()
    fireEvent.change(within(dialog).getByLabelText('Anbieter'), { target: { value: 'anthropic' } })
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Claude Familie' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'claude-opus-5-5' }))
    fireEvent.change(within(dialog).getByLabelText('API-Schlüssel'), { target: { value: 'sk-test-0000' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/ai/providers')).toBe(true))
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/ai/providers')!.body as Record<string, unknown>
    expect(body).toMatchObject({ preset: 'anthropic', name: 'Claude Familie', model: 'claude-opus-5-5', apiKey: 'sk-test-0000', baseUrl: null, parallelRequests: 4, reasoning: null })
  })

  it('shows the model list with capabilities, JIT hints and reasoning options', async () => {
    const api = fake()
    const dialog = await openDialog()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Modelle laden' }))
    const loaded = await within(dialog).findByTestId('model-badges-test/vision-chat-8b')
    expect(within(loaded).getByText('geladen')).toBeInTheDocument()
    expect(within(loaded).getByText('Bild')).toBeInTheDocument()
    expect(within(loaded).getByText('Kontext 32k')).toBeInTheDocument()
    const other = within(dialog).getByTestId('model-badges-test/text-4b')
    expect(within(other).getByText('nicht geladen')).toBeInTheDocument()
    expect(within(other).getByText('Kontext bis 40k')).toBeInTheDocument()
    expect(within(dialog).getByText(/1 Einbettungs- oder Spezialmodell ausgeblendet/)).toBeInTheDocument()
    expect(within(dialog).getByText(/Kontextfenster aus LM Studio \/api\/v1\/models/)).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /test\/text-4b/ }))
    expect(within(dialog).getByText(/LM Studio lädt es beim ersten Aufruf selbst \(JIT\)/)).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: /test\/vision-chat-8b/ }))
    expect((within(dialog).getByLabelText('Modell kann Bilder lesen (Scans)') as HTMLInputElement).checked).toBe(true)
    const reasoning = within(dialog).getByLabelText('Denken') as HTMLSelectElement
    expect([...reasoning.options].map((o) => o.textContent)).toEqual(['Modellvorgabe', 'Aus', 'An'])
    fireEvent.change(reasoning, { target: { value: 'on' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/ai/providers')).toBe(true))
    const body = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/ai/providers')!.body as Record<string, unknown>
    expect(body).toMatchObject({ preset: 'lmstudio', model: 'test/vision-chat-8b', supportsVision: true, reasoning: 'on', parallelRequests: 1, baseUrl: 'http://127.0.0.1:1234' })
    const listed = api.calls.find((c) => c.path === '/api/v1/ai/models')!.body as Record<string, unknown>
    expect(listed).toMatchObject({ preset: 'lmstudio', baseUrl: 'http://127.0.0.1:1234' })
  })

  it('warns when a task that needs images gets a model without vision', async () => {
    const warned = {
      ...settings,
      taskProviders: { ...settings.taskProviders, images: 'prov1', ocr: 'prov2' },
      tasks: tasks.map((t) =>
        t.task === 'images'
          ? { ...t, providerId: 'prov1', effectiveId: 'prov3', warning: 'no_vision' }
          : t.task === 'ocr'
            ? { ...t, providerId: 'prov2', effectiveId: 'prov3', warning: 'cloud_background' }
            : t,
      ),
    }
    const api = fake({ 'GET /api/v1/ai/settings': () => warned })
    await openPanel()
    const images = await screen.findByTestId('task-warning-images')
    expect(images.textContent).toBe('„LM Studio Test“ kann laut Angaben keine Bilder lesen. Stattdessen nimmt die Akte „Bild lokal“.')
    expect(screen.getByTestId('task-warning-ocr').textContent).toContain('nutzt deshalb nie die Cloud')
    expect(screen.queryByTestId('task-warning-thea')).toBeNull()
    const task = screen.getByTestId('task-images')
    expect(within(task).getByText('braucht Bilder')).toBeInTheDocument()
    const select = within(task).getByRole('combobox') as HTMLSelectElement
    expect([...select.options].map((o) => o.textContent)).toContain('Bild lokal · lokal · Bild')
    fireEvent.change(select, { target: { value: 'prov3' } })
    await waitFor(() =>
      expect((api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/ai/settings')?.body as { taskProviders: Record<string, string> }).taskProviders.images).toBe('prov3'),
    )
  })

  it('runs "Modell prüfen" step by step for a local provider', async () => {
    const steps: Record<string, unknown> = {}
    const results: Record<string, unknown> = {
      reachable: { step: 'reachable', status: 'ok', code: null, message: null, detail: '2', answer: null, durationMs: 40, inputTokens: null, outputTokens: null, reasoningTokens: null },
      answer: { step: 'answer', status: 'ok', code: null, message: null, detail: null, answer: 'bereit', durationMs: 900, inputTokens: 20, outputTokens: 2, reasoningTokens: null },
      json: { step: 'json', status: 'ok', code: null, message: null, detail: 'native', answer: '{"ergebnis": 12}', durationMs: 1200, inputTokens: 40, outputTokens: 9, reasoningTokens: 5 },
      vision: { step: 'vision', status: 'failed', code: 'not_read', message: null, detail: null, answer: 'keine Zahl', durationMs: 2000, inputTokens: 300, outputTokens: 3, reasoningTokens: null },
    }
    const api = fake({
      'POST /api/v1/ai/providers/prov1/check': (call) => {
        const step = (call.body as { steps: string[] }).steps[0]
        if (step === 'reachable') for (const key of Object.keys(steps)) delete steps[key]
        steps[step] = results[step]
        return { model: 'local-model', visionModel: 'local-model', checkedAt: '2026-12-05T10:00:00Z', steps: { ...steps }, vision: step === 'vision' ? false : null, structured: 'native' }
      },
    })
    const item = await openPanel()
    fireEvent.click(within(item).getByRole('button', { name: 'Modell prüfen' }))
    fireEvent.click(await within(item).findByRole('button', { name: 'Prüfung starten' }))
    await waitFor(() => expect(within(item).getByTestId('check-step-vision').textContent).toContain('fehlgeschlagen'))
    const posted = api.calls.filter((c) => c.path === '/api/v1/ai/providers/prov1/check').map((c) => (c.body as { steps: string[] }).steps)
    expect(posted).toEqual([['reachable'], ['answer'], ['json'], ['vision']])
    expect(api.calls.some((c) => c.path.endsWith('/check/preview'))).toBe(false) // local: no preview needed
    expect(within(item).getByTestId('check-step-reachable').textContent).toContain('2 Modelle gemeldet')
    expect(within(item).getByTestId('check-step-answer').textContent).toContain('bestanden')
    expect(within(item).getByTestId('check-step-json').textContent).toContain('JSON-Schema nativ')
    expect(within(item).getByTestId('check-step-json').textContent).toContain('(Denken 5)')
    expect(within(item).getByTestId('check-step-vision').textContent).toContain('Die Zahl im Testbild wurde nicht gelesen (Antwort: keine Zahl).')
    expect(within(item).getByText(/3 von 4 bestanden/)).toBeInTheDocument()
  })

  it('shows the egress preview of every probe before checking a cloud model', async () => {
    const previewOf = (step: string, text: string) => ({
      step,
      preview: {
        id: `pv-${step}`, sha256: `${step}-hash-0000000000000000`, expiresAt: '2026-12-05T10:10:00Z', purpose: 'ai.model_check', personId: null,
        provider: { id: 'prov2', name: 'Claude', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
        method: 'POST', url: 'https://api.anthropic.com/v1/messages', task: 'chat', bytes: 300, system: '',
        messages: [{ role: 'user', text }], images: [], schema: null, payloadText: '{}', requiresConfirmation: true,
      },
    })
    const api = fake({
      'POST /api/v1/ai/providers/prov2/check/preview': () => ({
        requiresConfirmation: true,
        steps: [previewOf('answer', 'Antworte nur mit dem Wort: bereit'), previewOf('json', 'Rechne 7 plus 5.'), previewOf('vision', 'Welche Zahl steht im Bild?')],
      }),
      'POST /api/v1/ai/providers/prov2/check': (call) => ({
        model: 'claude-sonnet-5-5', visionModel: 'claude-sonnet-5-5', checkedAt: '2026-12-05T10:00:00Z', vision: null, structured: null,
        steps: Object.fromEntries((call.body as { steps: string[] }).steps.map((s) => [s, { step: s, status: 'ok', code: null, message: null, detail: null, answer: null, durationMs: 10, inputTokens: null, outputTokens: null, reasoningTokens: null }])),
      }),
    })
    await openPanel()
    const item = screen.getByTestId('ai-provider-prov2')
    fireEvent.click(within(item).getByRole('button', { name: 'Modell prüfen' }))
    fireEvent.click(await within(item).findByRole('button', { name: 'Prüfung starten' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Ausgangsvorschau · Modell prüfen')).toBeInTheDocument()
    expect(within(dialog).getByText(/Diese 3 Proben gehen an den Anbieter/)).toBeInTheDocument()
    expect(within(dialog).getByText('Antworte nur mit dem Wort: bereit')).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/ai/providers/prov2/check')).toBe(false) // nothing sent yet
    fireEvent.click(within(dialog).getByRole('button', { name: 'Senden' }))
    await waitFor(() => expect(api.calls.filter((c) => c.path === '/api/v1/ai/providers/prov2/check')).toHaveLength(4))
    const bodies = api.calls.filter((c) => c.path === '/api/v1/ai/providers/prov2/check').map((c) => c.body as { steps: string[]; confirmations: Array<{ previewId: string }> })
    expect(bodies[0]).toMatchObject({ steps: ['reachable'], confirmations: [] })
    expect(bodies[1]).toMatchObject({ steps: ['answer'], confirmations: [{ step: 'answer', previewId: 'pv-answer', sha256: 'answer-hash-0000000000000000' }] })
    expect(bodies[3].confirmations[0].previewId).toBe('pv-vision')
  })
})
