import type { CaptureReviewerProps } from '@/core/registry/types'

/**
 * Kept as an alias for reviewers written before the integration: the optional review props (`focusedPointer`,
 * `onFocusPointer`, `confirmed`, `readOnly`) are now part of the registry's `CaptureReviewerProps`.
 */
export type ExtendedCaptureReviewerProps = CaptureReviewerProps
