/**
 * AI layer frontend (agent B). Other modules use:
 *   import { EgressPreviewDialog, useEgressPreview, useAiRun, aiErrorMessage } from '@/core/ai'
 */
export * from './api'
export { EgressPreviewDialog, type EgressPreviewDialogProps } from './EgressPreviewDialog'
export { aiErrorMessage } from './errors'
export { useAiRun, useEgressPreview, type AiRunController, type EgressPreviewController } from './useEgressPreview'
