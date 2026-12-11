/**
 * "Werte aus diesem Foto lesen": the AI extraction of kind `procedures.hearing` for one photo of the examination.
 *
 * - Start like the capture page: local providers start directly; a cloud provider answers 428 `preview_required`,
 *   then the egress preview is created, confirmed in the dialog and only the confirmed package is sent.
 * - Progress: captures started here are polled (`getCapture`) until `review` or `error`; captures started elsewhere
 *   (review queue) are found via the person's `extracting` list.
 * - Suggestions: captures in `review` whose document is one of the examination's reports, oldest first.
 * - `aiReady`: whether a provider is set up for extraction (text) or vision (photos) at all.
 */
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { aiErrorMessage, aiKeys, getAiSettings, useEgressPreview } from '@/core/ai'
import { ApiError } from '@/core/api'
import { captureKeys, extractionPreview, getCapture, listCaptures, startExtraction, type Capture } from '@/core/capture/api'
import type { Procedure } from '../api'
import { HEARING_KIND } from './types'

export type PhotoReading =
  | { state: 'starting' }
  | { state: 'reading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; captureId: string }

/** Text for the error code of a failed extraction (capture texts first, then the AI layer's). */
export function readErrorText(code: string | null | undefined, t: TFunction): string {
  if (!code) return t('capture:errors.unknown')
  if (code.startsWith('provider_')) {
    return t(`capture:errors.${code}`, { defaultValue: t('capture:errors.provider', { code: code.slice(9) }) })
  }
  return t(`capture:errors.${code}`, { defaultValue: '' }) || aiErrorMessage(new ApiError(409, code, ''), t)
}

function startErrorText(cause: unknown, t: TFunction): string {
  if (cause instanceof ApiError && cause.code !== 'local_only') {
    const text = t(`capture:errors.${cause.code}`, { defaultValue: '' })
    if (text) return text
  }
  return aiErrorMessage(cause, t)
}

export function useHearingReading(procedure: Procedure, enabled: boolean) {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const egress = useEgressPreview()
  const personId = procedure.personId
  const reportIds = useMemo(() => new Set(procedure.reports.map((report) => report.id)), [procedure.reports])
  const mine = (capture: Capture) => capture.kind === HEARING_KIND && capture.documentId !== null && reportIds.has(capture.documentId)

  const ai = useQuery({ queryKey: aiKeys.settings, queryFn: getAiSettings, enabled, staleTime: 60_000 })
  // Unknown while loading; if the settings cannot be read, the server decides on the click.
  const aiReady = ai.data ? Boolean(ai.data.effective.extract || ai.data.effective.vision) : ai.isError ? true : undefined

  const review = useQuery({
    queryKey: captureKeys.list(personId, 'review'),
    queryFn: () => listCaptures({ personId, status: 'review' }),
    enabled,
  })
  const extracting = useQuery({
    queryKey: captureKeys.list(personId, 'extracting'),
    queryFn: () => listCaptures({ personId, status: 'extracting' }),
    enabled,
    refetchInterval: (query) => (query.state.data?.items.some(mine) ? 2000 : false),
  })

  // Captures started on this page (per photo, the latest one), polled until they leave `extracting`.
  const [runs, setRuns] = useState<Record<string, string>>({})
  const [startErrors, setStartErrors] = useState<Record<string, string>>({})
  const listedRunning = (extracting.data?.items ?? []).filter(mine)
  const runIds = [...new Set([...Object.values(runs), ...listedRunning.map((capture) => capture.id)])]
  const polled = useQueries({
    queries: runIds.map((id) => ({
      queryKey: captureKeys.detail(id),
      queryFn: () => getCapture(id),
      refetchInterval: (query: { state: { data?: Capture } }) => (query.state.data?.status === 'extracting' ? 1500 : false),
    })),
  })
  const polledCaptures = polled.flatMap((query) => (query.data ? [query.data] : []))
  const finished = polledCaptures.filter((capture) => capture.status !== 'extracting').map((capture) => `${capture.id}:${capture.status}`).join('|')
  useEffect(() => {
    if (!finished) return
    void queryClient.invalidateQueries({ queryKey: ['capture', 'list'] })
    void queryClient.invalidateQueries({ queryKey: ['capture', 'counts'] })
  }, [finished, queryClient])

  const suggestions = (review.data?.items ?? []).filter(mine).sort((a, b) => a.createdAt.localeCompare(b.createdAt))

  const start = useMutation({
    mutationFn: async (documentId: string) => {
      const body = { documentId, kind: HEARING_KIND }
      try {
        return await startExtraction(body)
      } catch (cause) {
        if (!(cause instanceof ApiError && cause.code === 'preview_required')) throw cause
        const preview = await egress.confirm(async () => (await extractionPreview(body)).preview, { always: true })
        if (!preview) return null
        return await startExtraction({ ...body, previewId: preview.id, previewSha256: preview.sha256 })
      }
    },
    onMutate: (documentId) =>
      setStartErrors((current) => {
        const next = { ...current }
        delete next[documentId]
        return next
      }),
    onSuccess: async (capture, documentId) => {
      if (!capture) return
      setRuns((current) => ({ ...current, [documentId]: capture.id }))
      await queryClient.invalidateQueries({ queryKey: ['capture', 'counts'] })
    },
    onError: (cause, documentId) => setStartErrors((current) => ({ ...current, [documentId]: startErrorText(cause, t) })),
  })

  /** State per photo (document id): starting, reading, failed or a suggestion waiting. */
  const photos = new Map<string, PhotoReading>()
  for (const capture of suggestions) if (!photos.has(capture.documentId!)) photos.set(capture.documentId!, { state: 'ready', captureId: capture.id })
  for (const capture of listedRunning) photos.set(capture.documentId!, { state: 'reading' })
  for (const [documentId, captureId] of Object.entries(runs)) {
    const capture = polledCaptures.find((entry) => entry.id === captureId)
    if (!capture || capture.status === 'extracting') photos.set(documentId, { state: 'reading' })
    else if (capture.status === 'error') photos.set(documentId, { state: 'error', message: readErrorText(capture.error, t) })
  }
  for (const [documentId, message] of Object.entries(startErrors)) photos.set(documentId, { state: 'error', message })
  if (start.isPending && start.variables) photos.set(start.variables, { state: 'starting' })

  return {
    aiReady,
    suggestions,
    photos,
    /** A photo is being read right now (after a confirmed preview). */
    reading: [...photos.values()].some((photo) => photo.state === 'reading'),
    read: (documentId: string) => start.mutate(documentId),
    /** Same as `read`, for Thea's reading card: true once the reading runs, false if cancelled or failed. */
    readAsync: (documentId: string) =>
      start.mutateAsync(documentId).then(
        (capture) => capture !== null,
        () => false,
      ),
    dialog: egress.dialog,
  }
}

export type HearingReading = ReturnType<typeof useHearingReading>
