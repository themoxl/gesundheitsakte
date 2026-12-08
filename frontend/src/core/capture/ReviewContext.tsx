/**
 * Review state shared by the review page, the generic reviewer and module reviewers:
 *
 *   const review = useCaptureReview()
 *   review.focus('/items/0/value'); review.isConfirmed('/items/0/value'); review.checksFor(pointer)
 *
 * Module reviewers registered via `captureReviewers` can use it to join keyboard focus, source highlighting and
 * the violet "unverified" state (design.md: AI values stay dashed violet until a human confirms them).
 */
import { createContext, useContext, type ReactNode } from 'react'
import type { CaptureCheck } from './api'

export interface CaptureReviewState {
  captureId: string
  /** The capture came from an AI extraction (unconfirmed fields are styled `is-ki`). */
  aiExtracted: boolean
  readOnly: boolean
  focusedPointer: string | null
  focus: (pointer: string) => void
  confirmed: ReadonlySet<string>
  isConfirmed: (pointer: string) => boolean
  /** A field shows the violet AI style: extracted by AI and not yet confirmed. */
  isUnverified: (pointer: string) => boolean
  checksFor: (pointer: string) => CaptureCheck[]
  /** Jump the source view to a page (``.field-source`` button). */
  showPage: (pageNo: number) => void
  /** A human changed this value: it counts as verified (no longer violet). */
  edited: (pointer: string) => void
}

const CaptureReviewContext = createContext<CaptureReviewState | null>(null)

export function CaptureReviewProvider({ value, children }: { value: CaptureReviewState; children: ReactNode }) {
  return <CaptureReviewContext.Provider value={value}>{children}</CaptureReviewContext.Provider>
}

const FALLBACK: CaptureReviewState = {
  captureId: '',
  aiExtracted: false,
  readOnly: false,
  focusedPointer: null,
  focus: () => {},
  confirmed: new Set(),
  isConfirmed: () => false,
  isUnverified: () => false,
  checksFor: () => [],
  showPage: () => {},
  edited: () => {},
}

/** Review state; outside the review page a neutral fallback (reviewers stay usable in isolation/tests). */
export function useCaptureReview(): CaptureReviewState {
  return useContext(CaptureReviewContext) ?? FALLBACK
}
