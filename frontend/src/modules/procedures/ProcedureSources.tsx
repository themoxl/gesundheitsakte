/**
 * "Quelle" tab: report documents (core links, relation "report") and imaging studies (relation
 * "imaging_study", entity type of the imaging module – the section only appears when it is installed).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { formatDate } from '@/core/format'
import { Button, Icon, IconButton, Select, useToast } from '@/core/ui'
import {
  addImagingStudy,
  addReport,
  listDocuments,
  listImagingStudies,
  procedureKeys,
  removeImagingStudy,
  removeReport,
  type Procedure,
} from './api'

function Picker({
  label,
  options,
  busy,
  onPick,
  buttonLabel,
}: {
  label: string
  options: Array<{ value: string; label: string }>
  busy: boolean
  onPick: (value: string) => void
  buttonLabel: string
}) {
  const [choice, setChoice] = useState('')
  return (
    <div className="row proc-pick">
      <Select aria-label={label} value={choice} onChange={(e) => setChoice(e.target.value)} placeholder={label} options={options} />
      <Button
        size="small"
        icon="link"
        disabled={!choice}
        busy={busy}
        onClick={() => {
          onPick(choice)
          setChoice('')
        }}
      >
        {buttonLabel}
      </Button>
    </div>
  )
}

function ProcedureReports({ procedure, canWrite }: { procedure: Procedure; canWrite: boolean }) {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const toast = useToast()
  const personId = procedure.personId
  const documents = useQuery({
    queryKey: procedureKeys.documents(personId),
    queryFn: () => listDocuments(personId),
    enabled: canWrite,
  })
  const reportMutation = useMutation({
    mutationFn: ({ id, unlink }: { id: string; unlink: boolean }) =>
      unlink ? removeReport(procedure.id, id) : addReport(procedure.id, id),
    onSuccess: async (updated) => {
      queryClient.setQueryData(procedureKeys.detail(procedure.id), updated)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: procedureKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['thea'] }),
        queryClient.invalidateQueries({ queryKey: ['timeline'] }),
        queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
      ])
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })

  const linkedReports = new Set(procedure.reports.map((r) => r.id))
  const documentOptions = (documents.data?.items ?? [])
    .filter((d) => !linkedReports.has(d.id))
    .map((d) => ({
      value: d.id,
      label: [d.title || d.originalFilename, d.documentDate ? formatDate(d.documentDate) : null].filter(Boolean).join(' · '),
    }))

  return (
    <section className="stack">
      <h3>{t('source.title')}</h3>
      {procedure.reports.length === 0 ? (
        <p className="muted small">{t('source.empty')}</p>
      ) : (
        <ul className="proc-link-list">
          {procedure.reports.map((doc) => (
            <li key={doc.id} className="row">
              <Icon name="document" />
              <Link to={`/documents/${doc.id}`} className="proc-link-label">
                {doc.label || doc.id}
              </Link>
              {canWrite && (
                <IconButton
                  icon="x"
                  label={t('source.unlink')}
                  disabled={reportMutation.isPending}
                  onClick={() => reportMutation.mutate({ id: doc.id, unlink: true })}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite &&
        (documents.isSuccess && documents.data.items.length === 0 ? (
          <p className="muted small">{t('source.noDocuments')}</p>
        ) : (
          <Picker
            label={t('source.choose')}
            buttonLabel={t('source.link')}
            options={documentOptions}
            busy={reportMutation.isPending}
            onPick={(id) => reportMutation.mutate({ id, unlink: false })}
          />
        ))}
    </section>
  )
}

export function ProcedureSources({ procedure, canWrite }: { procedure: Procedure; canWrite: boolean }) {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const toast = useToast()
  const personId = procedure.personId
  const imaging = useQuery({ queryKey: procedureKeys.imaging(personId), queryFn: () => listImagingStudies(personId) })
  const imagingMutation = useMutation({
    mutationFn: ({ id, unlink }: { id: string; unlink: boolean }) =>
      unlink ? removeImagingStudy(procedure.id, id) : addImagingStudy(procedure.id, id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: procedureKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const linkedStudies = new Set(procedure.imagingStudies.map((s) => s.id))
  const studyOptions = (imaging.data?.items ?? [])
    .filter((s) => !linkedStudies.has(s.id))
    .map((s) => ({ value: s.id, label: s.label || s.id }))
  const showImaging = imaging.data?.available === true || procedure.imagingStudies.length > 0

  return (
    <div className="stack proc-sources">
      <ProcedureReports procedure={procedure} canWrite={canWrite} />
      {showImaging && (
        <section className="stack">
          <h3>{t('imaging.title')}</h3>
          {procedure.imagingStudies.length === 0 ? (
            <p className="muted small">{t('imaging.empty')}</p>
          ) : (
            <ul className="proc-link-list">
              {procedure.imagingStudies.map((study) => (
                <li key={study.id} className="row">
                  <Icon name="image" />
                  {study.available && study.url ? (
                    <Link to={study.url} className="proc-link-label" title={t('imaging.open')}>
                      {study.label || study.id}
                    </Link>
                  ) : (
                    <span className="proc-link-label muted">
                      {study.label || study.id} · {t('imaging.unavailable')}
                    </span>
                  )}
                  {canWrite && (
                    <IconButton
                      icon="x"
                      label={t('imaging.unlink')}
                      disabled={imagingMutation.isPending}
                      onClick={() => imagingMutation.mutate({ id: study.id, unlink: true })}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
          {canWrite && imaging.data?.available && (
            imaging.data.items.length === 0 ? (
              <p className="muted small">{t('imaging.none')}</p>
            ) : (
              <Picker
                label={t('imaging.choose')}
                buttonLabel={t('imaging.link')}
                options={studyOptions}
                busy={imagingMutation.isPending}
                onPick={(id) => imagingMutation.mutate({ id, unlink: false })}
              />
            )
          )}
        </section>
      )}
    </div>
  )
}
