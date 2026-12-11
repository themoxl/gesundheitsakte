/**
 * "Aus Dokument erfassen": pick a processed document of the active person and a capture kind, start the AI
 * extraction. Local providers start directly; a cloud provider answers 428 `preview_required` -> the egress
 * preview is shown and only the confirmed package is sent.
 * With `documentId` the document is fixed (the document page, Thea's "Werte auslesen" card) and only the kind is
 * chosen. Kinds that suit the document come first and the best one is preselected: a kind meant for the body part
 * the document is placed at (a photo at the ear -> hearing test), then kinds for its document kind.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '@/core/api'
import { aiErrorMessage, useEgressPreview } from '@/core/ai'
import { useBodyAssignments } from '@/core/body/api'
import { formatDate } from '@/core/format'
import { Button, Field, Select } from '@/core/ui'
import { captureKeys, extractionPreview, kindLabel, listDocuments, listSchemas, startExtraction, type CaptureSchemaInfo } from './api'
import './extract.css'

interface ExtractPanelProps {
  personId: string
  schemas: CaptureSchemaInfo[]
  /** Fixed document: only the kind is chosen. */
  documentId?: string
  /** Hide the explanation line (a card or a sidebar section has its own heading). */
  compact?: boolean
  /** Called with the new capture before its review page opens. */
  onStarted?: () => void
}

export function ExtractPanel({ personId, schemas, documentId: fixedDocument, compact = false, onStarted }: ExtractPanelProps) {
  const { t, i18n } = useTranslation('capture')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const egress = useEgressPreview()
  const [chosenDocument, setChosenDocument] = useState('')
  const [kind, setKind] = useState('')
  const [error, setError] = useState<string | null>(null)
  const documentId = fixedDocument ?? chosenDocument
  const documents = useQuery({ queryKey: captureKeys.documents(personId), queryFn: () => listDocuments(personId) })
  const placed = useBodyAssignments({ refType: 'document', refId: documentId }, Boolean(documentId))
  const ready = (documents.data?.items ?? []).filter((d) => d.status === 'ready')
  const document = ready.find((d) => d.id === documentId)
  const areas = useMemo(
    () => new Set(documentId ? (placed.data?.assignments ?? []).map((item) => item.area).filter((area): area is string => Boolean(area)) : []),
    [placed.data, documentId],
  )
  const kinds = useMemo(() => {
    const rank = (s: CaptureSchemaInfo) => {
      const kindMatch = document !== undefined && s.documentKinds.includes(document.kind)
      const areaMatch = (s.bodyAreas ?? []).some((area) => areas.has(area))
      return areaMatch && kindMatch ? 0 : kindMatch ? 1 : areaMatch ? 2 : 3
    }
    return [...schemas].sort((a, b) => rank(a) - rank(b) || kindLabel(schemas, a.kind, i18n.language).localeCompare(kindLabel(schemas, b.kind, i18n.language)))
  }, [schemas, document, areas, i18n.language])
  const selectedKind = kind || kinds[0]?.kind || ''

  const start = useMutation({
    mutationFn: async () => {
      const body = { documentId, kind: selectedKind }
      try {
        return await startExtraction(body)
      } catch (cause) {
        if (!(cause instanceof ApiError && cause.code === 'preview_required')) throw cause
        const preview = await egress.confirm(async () => (await extractionPreview(body)).preview, { always: true })
        if (!preview) return null
        return await startExtraction({ ...body, previewId: preview.id, previewSha256: preview.sha256 })
      }
    },
    onSuccess: async (capture) => {
      if (!capture) return
      await queryClient.invalidateQueries({ queryKey: captureKeys.all })
      onStarted?.()
      navigate(`/capture/${capture.id}`)
    },
    onError: (cause) => setError(aiErrorMessage(cause, t)),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    start.mutate()
  }

  return (
    <form className="cap-extract" onSubmit={submit} aria-label={t('extract.title')}>
      {egress.dialog}
      {!compact && <p className="tiny muted">{t(fixedDocument ? 'extract.hintDocument' : 'extract.hint')}</p>}
      {!fixedDocument && (
        <Field label={t('extract.document')}>
          <Select
            value={chosenDocument}
            onChange={(e) => setChosenDocument(e.target.value)}
            placeholder={ready.length ? t('extract.chooseDocument') : t('extract.noDocuments')}
            options={ready.map((d) => ({ value: d.id, label: `${d.title || d.originalFilename} · ${formatDate(d.documentDate ?? d.createdAt)}` }))}
          />
        </Field>
      )}
      <Field label={t('extract.kind')}>
        <Select
          value={selectedKind}
          onChange={(e) => setKind(e.target.value)}
          options={kinds.map((s) => ({ value: s.kind, label: kindLabel(schemas, s.kind, i18n.language) }))}
        />
      </Field>
      {schemas.length === 0 && <p className="tiny muted">{t('extract.noKinds')}</p>}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <Button type="submit" variant="primary" icon="sparkle" busy={start.isPending || egress.busy} disabled={!documentId || !selectedKind || (fixedDocument !== undefined && !document)}>
        {t('extract.start')}
      </Button>
    </form>
  )
}

/**
 * "Werte auslesen" for one document (document page, Thea card): loads the capture kinds itself. Nothing while the
 * document is still being processed or no kind is available.
 */
export function DocumentExtract({ personId, documentId, compact, onStarted }: { personId: string; documentId: string; compact?: boolean; onStarted?: () => void }) {
  const schemas = useQuery({ queryKey: captureKeys.schemas, queryFn: listSchemas, staleTime: 300_000 })
  if (!schemas.data?.length) return null
  return <ExtractPanel personId={personId} schemas={schemas.data} documentId={documentId} compact={compact} onStarted={onStarted} />
}
