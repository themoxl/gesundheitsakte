/**
 * Thea endpoints (backend `app/core/thea/api.py`). Responses are read defensively: other modules' tests run the
 * whole shell against a fake API whose unknown routes answer `{ items: [], total: 0 }`.
 */
import { api, apiFetch, unwrap, type Schemas } from '@/core/api'
import type { TheaCard, TheaContextBody, TheaMessage, TheaSettings, TheaSource, TheaThread } from './types'

export const theaKeys = {
  all: ['thea'] as const,
  settings: ['thea', 'settings'] as const,
  status: (personId: string | null) => ['thea', 'status', personId] as const,
  threads: (personId: string | null) => ['thea', 'threads', personId] as const,
}

export const DEFAULT_SETTINGS: TheaSettings = { enabled: true, modules: {}, proactiveAi: false, aiStatements: false }

export async function getSettings(): Promise<TheaSettings> {
  const data = (await unwrap(api.GET('/api/v1/thea/settings'))) as Partial<TheaSettings> | null
  return {
    enabled: data?.enabled !== false,
    modules: data && typeof data.modules === 'object' && data.modules ? data.modules : {},
    proactiveAi: data?.proactiveAi === true,
    aiStatements: data?.aiStatements === true,
  }
}

export const putSettings = (body: Schemas['TheaSettingsUpdate']) => unwrap(api.PUT('/api/v1/thea/settings', { body }))

export const getStatus = (personId: string | null) =>
  unwrap(api.GET('/api/v1/thea/status', { params: { query: { person_id: personId ?? undefined } } }))

export const dismissStatement = (statementId: string) =>
  unwrap(api.POST('/api/v1/thea/statements/{statement_id}/dismiss', { params: { path: { statement_id: statementId } } }))

export const resetDismissed = () => unwrap(api.DELETE('/api/v1/thea/statements/dismissed'))

export const aiStatementsPreview = (context: TheaContextBody) =>
  unwrap(api.POST('/api/v1/thea/statements/ai/preview', { body: { context } }))

export const startAiStatements = (context: TheaContextBody, preview?: { id: string; sha256: string } | null) =>
  unwrap(
    api.POST('/api/v1/thea/statements/ai', {
      body: { context, previewId: preview?.id ?? null, previewSha256: preview?.sha256 ?? null },
    }),
  )

export const askPreview = (body: Schemas['TheaAskRequest']) => unwrap(api.POST('/api/v1/thea/ask/preview', { body }))

export const cancelAsk = (runId: string) =>
  unwrap(api.POST('/api/v1/thea/ask/{run_id}/cancel', { params: { path: { run_id: runId } } }))

export async function listThreads(personId: string | null): Promise<TheaThread[]> {
  const data: unknown = await unwrap(api.GET('/api/v1/thea/threads', { params: { query: { person_id: personId ?? undefined } } }))
  return Array.isArray(data) ? (data as TheaThread[]) : []
}

export async function getThread(threadId: string): Promise<TheaMessage[]> {
  const data = (await unwrap(api.GET('/api/v1/thea/threads/{thread_id}', { params: { path: { thread_id: threadId } } }))) as
    | { messages?: unknown }
    | null
  return Array.isArray(data?.messages) ? (data.messages as TheaMessage[]) : []
}

export const newThread = (personId: string | null) => unwrap(api.POST('/api/v1/thea/threads', { body: { personId } }))

export const createCard = (body: Schemas['TheaCardCreate']) => unwrap(api.POST('/api/v1/thea/cards', { body }))

export const applyCard = (cardId: string, personId: string | null) =>
  unwrap(api.POST('/api/v1/thea/cards/{card_id}/apply', { params: { path: { card_id: cardId } }, body: { personId } }))

export const discardCard = (cardId: string, personId: string | null) =>
  unwrap(api.POST('/api/v1/thea/cards/{card_id}/discard', { params: { path: { card_id: cardId } }, body: { personId } }))

// --- SSE -----------------------------------------------------------------------------------------
export type AskEvent =
  | { event: 'status'; data: { runId?: string; threadId?: string; state?: string; text?: string } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'sources'; data: TheaSource[] }
  | { event: 'warning'; data: { text: string } }
  | { event: 'card'; data: TheaCard }
  | { event: 'done'; data: { status: 'done' | 'refused' | 'cancelled'; messageId?: string; threadId?: string } }
  | { event: 'error'; data: { code: string; message: string } }

/** Parse complete SSE blocks out of `buffer`; returns the events and the unfinished rest. */
export function parseSse(buffer: string): { events: AskEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, '\n')
  const blocks = normalized.split('\n\n')
  const rest = blocks.pop() ?? ''
  const events: AskEvent[] = []
  for (const block of blocks) {
    let event = 'message'
    const data: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
    }
    if (!data.length) continue
    try {
      events.push({ event, data: JSON.parse(data.join('\n')) } as AskEvent)
    } catch {
      /* ignore malformed block */
    }
  }
  return { events, rest }
}

/** POST /thea/ask and feed every SSE event to `onEvent`. Errors before the stream throw `ApiError`. */
export async function streamAsk(body: Schemas['TheaAskBody'], onEvent: (event: AskEvent) => void, signal?: AbortSignal): Promise<void> {
  const response = await apiFetch('/api/v1/thea/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.body) {
    const { events } = parseSse(`${await response.text()}\n\n`)
    events.forEach(onEvent)
    return
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parsed = parseSse(buffer)
    buffer = parsed.rest
    parsed.events.forEach(onEvent)
  }
  buffer += decoder.decode()
  if (buffer.trim()) parseSse(`${buffer}\n\n`).events.forEach(onEvent)
}
