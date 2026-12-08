/**
 * "Aus Dokument erfassen": pick a processed document of the active person and a capture kind, start the AI
 * extraction. Local providers start directly; a cloud provider answers 428 `preview_required` -> the egress
 * preview is shown and only the confirmed package is sent.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '@/core/api'
import { aiErrorMessage, useEgressPreview } from '@/core/ai'
import { formatDate } from '@/core/format'
import { Button, Field, Select } from '@/core/ui'
import { captureKeys, extractionPreview, kindLabel, listDocuments, startExtraction, type CaptureSchemaInfo } from './api'

export function ExtractPanel({ personId, schemas }: { personId: string; schemas: CaptureSchemaInfo[] }) {
  const { t, i18n } = useTranslation('capture')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const egress = useEgressPreview()
  const [documentId, setDocumentId] = useState('')
  const [kind, setKind] = useState('')
  const [error, setError] = useState<string | null>(null)
  const documents = useQuery({ queryKey: captureKeys.documents(personId), queryFn: () => listDocuments(personId) })
  const ready = (documents.data?.items ?? []).filter((d) => d.status === 'ready')
  const document = ready.find((d) => d.id === documentId)
  const kinds = useMemo(() => {
    const matching = (s: CaptureSchemaInfo) => (document && s.documentKinds.includes(document.kind) ? 0 : 1)
    return [...schemas].sort((a, b) => matching(a) - matching(b) || kindLabel(schemas, a.kind, i18n.language).localeCompare(kindLabel(schemas, b.kind, i18n.language)))
  }, [schemas, document, i18n.language])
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
      <p className="tiny muted">{t('extract.hint')}</p>
      <Field label={t('extract.document')}>
        <Select
          value={documentId}
          onChange={(e) => setDocumentId(e.target.value)}
          placeholder={ready.length ? t('extract.chooseDocument') : t('extract.noDocuments')}
          options={ready.map((d) => ({ value: d.id, label: `${d.title || d.originalFilename} · ${formatDate(d.documentDate ?? d.createdAt)}` }))}
        />
      </Field>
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
      <Button type="submit" variant="primary" icon="sparkle" busy={start.isPending || egress.busy} disabled={!documentId || !selectedKind}>
        {t('extract.start')}
      </Button>
    </form>
  )
}
