/** Thea frontend (docs/thea.md §8). Pages only need `useTheaContext`. Owned by agent B during the parallel phase. */
export { TheaDock } from './TheaDock'
export { TheaTopbarButton } from './TheaTopbarButton'
export { TheaRoot, useThea, useTheaOptional, type ConversationState, type TheaRootState } from './TheaRoot'
export type { ChatMessage, TheaCard, TheaContextInput, TheaReader, TheaSource, TheaStatement, TheaUiState } from './types'
export { useTheaContext, useTheaReader, useTheaStatements } from './useTheaContext'
// additive (agent B): pointing at `[data-thea-ref="type:id"]` elements, safe Markdown, figure
export { clearPointer, pointAt, pointAtRef } from './TheaPointer'
export { Markdown } from './Markdown'
export { TheaGhost } from './TheaGhost'
