import type { TFunction } from 'i18next'
import { ApiError, errorMessage } from '@/core/api'

/**
 * Error text for AI flows: `ai:errors.<code>` first (local_only, preview_required, preview_stale, ai_off …),
 * then the common errors. `local_only` names the person when the person flag caused it.
 */
export function aiErrorMessage(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    if (error.code === 'local_only') {
      const name = typeof error.detail.personName === 'string' ? error.detail.personName : ''
      return name ? t('ai:errors.local_only_person', { name }) : t('ai:errors.local_only')
    }
    if (error.code === 'ai_provider_error' && error.message) return t('ai:errors.ai_provider_error', { message: error.message })
    const key = `ai:errors.${error.code}`
    const text = t(key, { defaultValue: '' })
    if (text) return text
  }
  return errorMessage(error, t)
}
