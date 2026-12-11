/**
 * Upload: shared uploader hook (toasts, invalidation) + the dialog "Mit Angaben hochladen" (person, kind,
 * date, provider, title applied to all chosen files). The person is always visible as `.badge.person`.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { formatBytes } from '@/core/format'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, DateInput, Dialog, Field, IconButton, Input, PersonBadge, Select, useToast } from '@/core/ui'
import { ACCEPT, documentKeys, UPLOAD_KINDS, uploadDocument, useProvidersLookup, type UploadKind } from './api'

export interface UploadOptions {
  personId: string
  kind: UploadKind
  title?: string
  documentDate?: string | null
  providerId?: string | null
}

/** Uploads files one by one; returns the ids of the stored (or already existing) documents. */
export function useUploader() {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState(0)

  const upload = async (files: File[], options: UploadOptions): Promise<string[]> => {
    const ids: string[] = []
    setBusy((n) => n + files.length)
    for (const file of files) {
      try {
        const result = await uploadDocument({ file, ...options })
        ids.push(result.document.id)
        toast(result.duplicate ? t('upload.duplicate', { name: file.name }) : t('upload.done', { name: file.name }), {
          tone: result.duplicate ? 'info' : 'default',
        })
      } catch (error) {
        toast(`${file.name}: ${errorMessage(error, t)}`, { tone: 'error' })
      } finally {
        setBusy((n) => n - 1)
      }
    }
    await queryClient.invalidateQueries({ queryKey: documentKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['timeline'] })
    await queryClient.invalidateQueries({ queryKey: bodyKeys.overview })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
    return ids
  }
  return { upload, busy }
}

export interface UploadDialogProps {
  open: boolean
  onClose: () => void
  defaultPersonId: string | null
  defaultKind?: UploadKind
  onUploaded?: (ids: string[]) => void
}

export function UploadDialog({ open, onClose, defaultPersonId, defaultKind = 'auto', onUploaded }: UploadDialogProps) {
  const { t } = useTranslation('documents')
  const { persons } = useActivePerson()
  const writable = persons.filter((p) => p.canWrite)
  const providers = useProvidersLookup()
  const { upload, busy } = useUploader()
  const picker = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>([])
  const [personId, setPersonId] = useState('')
  const [kind, setKind] = useState<UploadKind>(defaultKind)
  const [title, setTitle] = useState('')
  const [documentDate, setDocumentDate] = useState<string | null>(null)
  const [providerId, setProviderId] = useState('')

  useEffect(() => {
    if (open) {
      setFiles([])
      setTitle('')
      setDocumentDate(null)
      setProviderId('')
      setKind(defaultKind)
      const preferred = writable.find((p) => p.id === defaultPersonId) ?? writable[0]
      setPersonId(preferred?.id ?? '')
    }
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps -- reset only when the dialog opens

  const person = writable.find((p) => p.id === personId)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!personId || files.length === 0) return
    const ids = await upload(files, {
      personId,
      kind,
      title: title.trim() || undefined,
      documentDate,
      providerId: providerId || null,
    })
    onUploaded?.(ids)
    onClose()
  }

  return (
    <Dialog
      open={open}
      title={t('upload.dialogTitle')}
      onClose={onClose}
      width={560}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button type="submit" form="doc-upload-form" variant="primary" icon="upload" busy={busy > 0} disabled={!personId || files.length === 0}>
            {t('upload.submit')}
          </Button>
        </>
      }
    >
      <form id="doc-upload-form" className="doc-upload-form" onSubmit={submit}>
        <div className="row wrap">
          <span className="small muted">{t('upload.for')}</span>
          {person && <PersonBadge name={person.displayName} color={person.color} />}
        </div>
        {writable.length > 1 && (
          <Field label={t('upload.person')}>
            <Select value={personId} onChange={(e) => setPersonId(e.target.value)} options={writable.map((p) => ({ value: p.id, label: p.displayName }))} />
          </Field>
        )}
        <div className="field">
          <span className="field-label">{t('upload.files')}</span>
          <div className="row wrap">
            <Button icon="upload" onClick={() => picker.current?.click()}>
              {t('upload.chooseFiles')}
            </Button>
            <span className="small muted">{files.length ? t('upload.selected', { count: files.length }) : t('upload.noFiles')}</span>
          </div>
          <input
            ref={picker}
            type="file"
            hidden
            multiple
            accept={ACCEPT}
            data-testid="doc-upload-input"
            onChange={(e) => {
              const chosen = Array.from(e.target.files ?? [])
              if (chosen.length) setFiles((list) => [...list, ...chosen])
              e.target.value = ''
            }}
          />
          {files.length > 0 && (
            <ul className="doc-upload-files">
              {files.map((file, index) => (
                <li key={`${file.name}-${index}`}>
                  <span className="grow">{file.name}</span>
                  <span className="tiny muted">{formatBytes(file.size)}</span>
                  <IconButton icon="x" label={t('upload.removeFile', { name: file.name })} onClick={() => setFiles((list) => list.filter((_, i) => i !== index))} />
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="field-row">
          <Field label={t('fields.kind')} hint={kind === 'auto' ? t('upload.autoHint') : undefined}>
            <Select value={kind} onChange={(e) => setKind(e.target.value as UploadKind)} options={UPLOAD_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))} />
          </Field>
          <Field label={t('fields.date')}>
            <DateInput value={documentDate} onValueChange={setDocumentDate} />
          </Field>
        </div>
        <Field label={t('fields.provider')}>
          <Select
            value={providerId}
            onChange={(e) => setProviderId(e.target.value)}
            placeholder={t('fields.noProvider')}
            options={(providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))}
          />
        </Field>
        <Field label={t('fields.title')} hint={t('upload.titleHint')}>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
        </Field>
        <p className="tiny muted">{t('originalUntouched')}</p>
      </form>
    </Dialog>
  )
}
