/**
 * Hooks around the egress preview.
 *
 *   const egress = useEgressPreview()
 *   const preview = await egress.confirm(() => createPreview(body))   // null = cancelled
 *   if (preview) await runPreview(preview)
 *   return <>{egress.dialog}…</>
 *
 *   const ai = useAiRun()                                           // generic: preview -> confirm -> run
 *   const result = await ai.run({ purpose: 'imaging.slices', personId, task: 'vision', messages, images })
 *
 * Local providers skip the dialog unless `always` is set (they do not need a preview).
 */
import { useCallback, useRef, useState, type ReactElement, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { createPreview, runPreview, type AiPreview, type AiPreviewRequest, type AiRunResult } from './api'
import { EgressPreviewDialog } from './EgressPreviewDialog'
import { aiErrorMessage } from './errors'

export interface EgressPreviewController {
  /** Create the preview, show it (cloud) and resolve with the confirmed preview or `null` if cancelled.
   *  `note` is shown in the dialog (e.g. what happens with follow-up questions). */
  confirm: (create: () => Promise<AiPreview>, options?: ConfirmOptions) => Promise<AiPreview | null>
  /** Render this element once in the component. */
  dialog: ReactElement
  busy: boolean
}

export interface ConfirmOptions {
  always?: boolean
  note?: ReactNode
}

export function useEgressPreview(): EgressPreviewController {
  const [preview, setPreview] = useState<AiPreview | null>(null)
  const [note, setNote] = useState<ReactNode>(null)
  const [busy, setBusy] = useState(false)
  const resolver = useRef<((value: AiPreview | null) => void) | null>(null)

  const confirm = useCallback(async (create: () => Promise<AiPreview>, options?: ConfirmOptions) => {
    setBusy(true)
    let created: AiPreview
    try {
      created = await create()
    } finally {
      setBusy(false)
    }
    if (!created.requiresConfirmation && !options?.always) return created
    return new Promise<AiPreview | null>((resolve) => {
      resolver.current = resolve
      setNote(options?.note ?? null)
      setPreview(created)
    })
  }, [])

  const close = (value: AiPreview | null) => {
    resolver.current?.(value)
    resolver.current = null
    setPreview(null)
  }

  const dialog = (
    <EgressPreviewDialog preview={preview} open={preview !== null} note={note} onConfirm={(p) => close(p)} onCancel={() => close(null)} />
  )
  return { confirm, dialog, busy }
}

export interface AiRunController {
  run: (body: AiPreviewRequest) => Promise<AiRunResult | null>
  dialog: ReactElement
  busy: boolean
  error: string | null
}

/** Generic AI call from the browser: preview (dialog for cloud) -> run exactly the confirmed package. */
export function useAiRun(): AiRunController {
  const { t } = useTranslation('ai')
  const egress = useEgressPreview()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = useCallback(
    async (body: AiPreviewRequest) => {
      setError(null)
      try {
        const preview = await egress.confirm(() => createPreview(body))
        if (!preview) return null
        setBusy(true)
        return await runPreview(preview)
      } catch (cause) {
        setError(aiErrorMessage(cause, t))
        throw cause
      } finally {
        setBusy(false)
      }
    },
    [egress, t],
  )
  return { run, dialog: egress.dialog, busy: busy || egress.busy, error }
}
