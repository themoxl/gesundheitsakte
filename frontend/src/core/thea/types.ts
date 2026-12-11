import type { Schemas } from '@/core/api'

/** What a page publishes (docs/thea.md §8). Only identifiers and labels - never values. */
export interface TheaContextInput {
  module: string
  screen: string
  personId?: string | null
  entities?: Array<{ type: string; id: string; label?: string }>
  selection?: { type: string; id: string; label?: string } | null
  range?: { from?: string | null; to?: string | null } | null
  field?: { name: string; label?: string; captureId?: string | null } | null
  viewText?: string
}

export type TheaStatement = Schemas['TheaStatement']
export type TheaStatementsResponse = Schemas['TheaStatementsResponse']
export type TheaContextBody = Schemas['TheaContext']
// additive (agent B)
export type TheaSource = Schemas['TheaSource']
export type TheaAction = Schemas['TheaAction']
export type TheaCard = Schemas['TheaCardRead']
/** A page that can start reading values in place (registered with `useTheaReader`). */
export interface TheaReader {
  /** What will be read, e.g. "Foto 2" */
  label?: string
  /** Starts the reading (cloud: after the egress preview); false if it did not start (cancelled, failed). */
  start: () => Promise<boolean>
}
export type TheaMessage = Schemas['TheaMessageRead']
export type TheaThread = Schemas['TheaThreadRead']
export type TheaSettings = Schemas['TheaSettingsRead']
export type TheaStatus = Schemas['TheaStatus']
export type TheaAiOptions = Schemas['TheaAiOptions']

/** Ghost/UI state (thea.md §8 "Zustände"). */
export type TheaUiState = 'ready' | 'thinking' | 'speaking' | 'waiting'

export type CardStatus = 'offen' | 'uebernommen' | 'verworfen' | 'veraltet'

/** One conversation entry in the dock (server message or the one being streamed). */
export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  status: 'streaming' | 'done' | 'refused' | 'cancelled' | 'error'
  sources: TheaSource[]
  warnings: string[]
  card: TheaCard | null
  errorCode?: string | null
  errorText?: string | null
}
