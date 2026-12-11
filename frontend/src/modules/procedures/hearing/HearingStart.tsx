/**
 * "Hörtest erfassen": one short step instead of the full examination form. Drop or pick photos/PDFs of the
 * printout, or tick ones already in the record (photos placed at the ear and not yet part of an examination are
 * ticked from the start), check the date (the photos' date, else today), "Weiter" creates the examination, links
 * the files and opens the hearing page with the photo beside the values. Starting without a photo stays possible.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { ACCEPT } from '@/core/documents/api'
import { formatBytes, todayIso } from '@/core/format'
import { Button, DateInput, Field, FileDrop, Icon, IconButton, PersonBadge, TextButton } from '@/core/ui'
import { createProcedure, procedureKeys } from '../api'
import { dayOf, RecordPick, useRecordPick } from './RecordPick'
import { useReportUploads } from './useReportUploads'
import './hearing-start.css'

interface HearingStartProps {
  personId: string
  personName: string
  personColor?: string | null
  onCancel: () => void
}

export function HearingStart({ personId, personName, personColor, onCancel }: HearingStartProps) {
  const { t } = useTranslation('procedures')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const uploads = useReportUploads()
  const [files, setFiles] = useState<File[]>([])
  const [typedDate, setTypedDate] = useState<{ value: string | null } | null>(null)

  const pick = useRecordPick(personId)
  const pickedFiles = pick.pickedFiles
  const photosDate = pickedFiles.map(dayOf).sort()[0] ?? null
  const date = typedDate ? typedDate.value : (photosDate ?? todayIso())
  const hasFiles = files.length > 0 || pickedFiles.length > 0

  const start = useMutation({
    mutationFn: async (withFiles: boolean) => {
      const procedure = await createProcedure({
        personId,
        kind: 'function_test',
        title: t('hearing.defaultTitle'),
        bodyRegion: t('hearing.defaultRegion'),
        performedOn: date ?? todayIso(),
      })
      queryClient.setQueryData(procedureKeys.detail(procedure.id), procedure)
      const existing = pickedFiles.map((file) => file.id)
      const linked = withFiles && hasFiles ? await uploads.uploadAndLink(procedure, files, procedure.performedOn, existing) : []
      return { procedure, linked }
    },
    onSuccess: async ({ procedure, linked }) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: procedureKeys.all }),
        queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['timeline'] }),
        queryClient.invalidateQueries({ queryKey: ['thea'] }),
      ])
      navigate(`/procedures/${procedure.id}/hearing${linked.length > 0 ? '' : '?edit=1'}`)
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (hasFiles && date) start.mutate(true)
  }
  const busy = start.isPending

  return (
    <form className="stack proc-hearing-start" onSubmit={submit} aria-label={t('hearing.create')}>
      <div className="row proc-form-head">
        <h3>{t('hearing.create')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <p className="small muted">{t('hearing.start.intro')}</p>
      <RecordPick pick={pick} disabled={busy} />
      <FileDrop
        accept={ACCEPT}
        disabled={busy}
        label={t('hearing.start.drop')}
        hint={t('hearing.start.dropHint')}
        onFiles={(chosen) => setFiles((current) => [...current, ...chosen.filter((file) => !current.some((c) => c.name === file.name && c.size === file.size))])}
      />
      {files.length > 0 && (
        <ul className="list-plain stack proc-hearing-start-files" aria-label={t('hearing.start.files')}>
          {files.map((file, index) => (
            <li key={`${file.name}-${file.size}-${index}`} className="row">
              <Icon name={file.type === 'application/pdf' ? 'document' : 'image'} />
              <span className="grow proc-hearing-start-name">{file.name}</span>
              <span className="tiny muted">{formatBytes(file.size)}</span>
              <IconButton
                icon="x"
                label={t('hearing.start.remove', { name: file.name })}
                disabled={busy}
                onClick={() => setFiles((current) => current.filter((_, position) => position !== index))}
              />
            </li>
          ))}
        </ul>
      )}
      <Field label={t('hearing.start.date')} error={date ? undefined : t('hearing.start.dateMissing')}>
        <DateInput value={date} onValueChange={(value) => setTypedDate({ value })} max={todayIso()} required disabled={busy} />
      </Field>
      {start.error && <p className="field-error" role="alert">{errorMessage(start.error, t, 'procedures')}</p>}
      <div className="row wrap">
        <Button type="submit" variant="primary" busy={busy && start.variables === true} disabled={busy || !hasFiles || !date}>
          {t('hearing.start.next')}
        </Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>{t('common:actions.cancel')}</Button>
      </div>
      <p className="small">
        <TextButton disabled={busy || !date} onClick={() => start.mutate(false)}>
          {t('hearing.start.withoutPhoto')}
        </TextButton>
      </p>
    </form>
  )
}
