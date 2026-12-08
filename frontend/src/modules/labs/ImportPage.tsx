/**
 * CSV import (`Labor-CSV` format or any table with a column mapping) -> preview -> capture in review ->
 * human check in the LabReportReviewer -> apply. Nothing is written before "Übernehmen".
 */
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { formatDate } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, DateInput, EmptyState, Field, FileDrop, Input, KeyValue, LoadingLine, PersonBadge, Select, useToast } from '@/core/ui'
import {
  applyCapture,
  discardCapture,
  getCapture,
  isPreview,
  labErrorMessage,
  labKeys,
  saveCapturePayload,
  uploadCsv,
  useInvalidateLabs,
  type CsvMapping,
  type CsvPreview,
  type LabReportPayload,
} from './api'
import { LabReportReviewer } from './LabReportReviewer'
import './labs.css'

const ACCEPT = '.csv,.txt,text/csv,text/plain'

function MappingEditor({ preview, mapping, onChange }: { preview: CsvPreview; mapping: CsvMapping; onChange: (m: CsvMapping) => void }) {
  const { t } = useTranslation('labs')
  const headerOptions = preview.headers.map((h) => ({ value: h, label: h }))
  const fixed = new Set([mapping.name, mapping.unit, mapping.reference, mapping.flag, mapping.value, mapping.date].filter(Boolean))
  const pick = (key: keyof CsvMapping) => (value: string) => onChange({ ...mapping, [key]: value || null })
  const valueColumns = mapping.valueColumns ?? {}
  return (
    <div className="stack lab-mapping">
      <h3>{t('import.mapping')}</h3>
      <div className="field-row3">
        <Field label={t('import.columns.name')}>
          <Select value={mapping.name} onChange={(e) => onChange({ ...mapping, name: e.target.value })} options={headerOptions} />
        </Field>
        <Field label={t('import.columns.unit')}>
          <Select value={mapping.unit ?? ''} onChange={(e) => pick('unit')(e.target.value)} options={headerOptions} placeholder="–" />
        </Field>
        <Field label={t('import.columns.reference')}>
          <Select value={mapping.reference ?? ''} onChange={(e) => pick('reference')(e.target.value)} options={headerOptions} placeholder="–" />
        </Field>
        <Field label={t('import.columns.flag')}>
          <Select value={mapping.flag ?? ''} onChange={(e) => pick('flag')(e.target.value)} options={headerOptions} placeholder="–" />
        </Field>
        <Field label={t('import.columns.value')} hint={t('import.columns.valueHint')}>
          <Select value={mapping.value ?? ''} onChange={(e) => pick('value')(e.target.value)} options={headerOptions} placeholder="–" />
        </Field>
        <Field label={t('import.columns.date')}>
          <Select value={mapping.date ?? ''} onChange={(e) => pick('date')(e.target.value)} options={headerOptions} placeholder="–" />
        </Field>
        <Field label={t('import.columns.defaultDate')}>
          <DateInput value={mapping.defaultDate ?? null} onValueChange={(v) => onChange({ ...mapping, defaultDate: v })} />
        </Field>
      </div>
      <h4>{t('import.valueColumns')}</h4>
      <p className="tiny muted">{t('import.valueColumnsHint')}</p>
      <div className="lab-value-columns">
        {preview.headers
          .filter((h) => !fixed.has(h) && !preview.ignoredColumns.includes(h))
          .map((header) => (
            <Field key={header} label={header}>
              <DateInput
                value={valueColumns[header] ?? null}
                onValueChange={(value) => {
                  const next = { ...valueColumns }
                  if (value) next[header] = value
                  else delete next[header]
                  onChange({ ...mapping, valueColumns: next })
                }}
              />
            </Field>
          ))}
      </div>
    </div>
  )
}

function CaptureReview({ captureId, onDone }: { captureId: string; onDone: () => void }) {
  const { t } = useTranslation('labs')
  const toast = useToast()
  const invalidate = useInvalidateLabs()
  const { personId } = useActivePerson()
  const [payload, setPayload] = useState<LabReportPayload | null>(null)
  const [dirty, setDirty] = useState(false)
  const [focus, setFocus] = useState<{ index: number; label: string } | null>(null)
  const capture = useQuery({ queryKey: labKeys.capture(captureId), queryFn: () => getCapture(captureId) })
  const current = payload ?? (capture.data?.payload as LabReportPayload | undefined) ?? null

  useTheaContext({
    module: 'labs',
    screen: 'review',
    personId,
    entities: [{ type: 'capture', id: captureId, label: t('import.title') }],
    field: focus ? { name: `/items/${focus.index}`, label: focus.label, captureId } : null,
    viewText: t('import.viewText'),
  })

  const save = useMutation({
    mutationFn: (next: LabReportPayload) => saveCapturePayload(captureId, next),
    onSuccess: (result) => {
      setPayload(result.payload as LabReportPayload)
      setDirty(false)
      capture.refetch()
    },
    onError: (error) => toast(labErrorMessage(error, t), { tone: 'error' }),
  })
  const apply = useMutation({
    mutationFn: async () => {
      if (dirty && current) await saveCapturePayload(captureId, current)
      return applyCapture(captureId)
    },
    onSuccess: async (result) => {
      await invalidate()
      toast(t('import.applied', { count: Math.max(0, (result.appliedRefs?.length ?? 1) - 1) }))
      onDone()
    },
    onError: (error) => toast(labErrorMessage(error, t), { tone: 'error' }),
  })
  const discard = useMutation({
    mutationFn: () => discardCapture(captureId),
    onSuccess: async () => {
      await invalidate()
      toast(t('import.discarded'))
      onDone()
    },
  })

  if (capture.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (capture.error || !capture.data || !current) return <EmptyState error icon="alert" title={labErrorMessage(capture.error, t)} />
  if (capture.data.status !== 'review') return <EmptyState compact icon="check" title={t('import.closed')} />

  return (
    <div className="stack">
      <LabReportReviewer
        captureId={captureId}
        kind={capture.data.kind}
        payload={current}
        checks={capture.data.checks}
        onChange={(next) => {
          setPayload(next as LabReportPayload)
          setDirty(true)
        }}
        onFocusItem={(index, label) => setFocus({ index, label })}
      />
      <div className="row wrap">
        <Button variant="ghost" busy={discard.isPending} onClick={() => discard.mutate()}>
          {t('import.discard')}
        </Button>
        <span className="spacer" />
        {dirty && <span className="tiny muted">{t('import.unsaved')}</span>}
        <Button busy={save.isPending} disabled={!dirty} onClick={() => current && save.mutate(current)}>
          {t('import.recheck')}
        </Button>
        <Button variant="primary" busy={apply.isPending} onClick={() => apply.mutate()}>
          {t('import.apply')}
        </Button>
      </div>
    </div>
  )
}

export default function ImportPage() {
  const { t } = useTranslation('labs')
  const navigate = useNavigate()
  const { person, personId } = useActivePerson()
  const [file, setFile] = useState<File | null>(null)
  const [labName, setLabName] = useState('')
  const [preview, setPreview] = useState<CsvPreview | null>(null)
  const [mapping, setMapping] = useState<CsvMapping | null>(null)
  const [captureId, setCaptureId] = useState<string | null>(null)

  useTheaContext({ module: 'labs', screen: 'import', personId, viewText: t('import.viewText') })

  const runPreview = useMutation({
    mutationFn: (input: { file: File; mapping: CsvMapping | null }) =>
      uploadCsv({ file: input.file, personId: personId!, mode: 'preview', mapping: input.mapping, labName }),
    onSuccess: (result) => {
      if (!isPreview(result)) return
      setPreview(result)
      setMapping(result.mapping)
    },
  })
  const createCapture = useMutation({
    mutationFn: () => uploadCsv({ file: file!, personId: personId!, mode: 'capture', mapping, labName }),
    onSuccess: (result) => {
      if (!isPreview(result)) setCaptureId(result.captureId)
    },
  })

  if (!person || !personId) return <EmptyState icon="users" title={t('noPerson')} />
  if (!person.canWrite) return <EmptyState icon="shield" title={t('entry.readOnly')} />

  const choose = (files: File[]) => {
    const chosen = files[0]
    if (!chosen) return
    setFile(chosen)
    setPreview(null)
    setCaptureId(null)
    runPreview.mutate({ file: chosen, mapping: null })
  }
  const items = (preview?.payload.items as unknown[] | undefined) ?? []

  return (
    <Page
      title={t('import.title')}
      breadcrumb={
        <>
          <Link to="/labs">{t('nav.title')}</Link> › <span>{t('import.title')}</span>
        </>
      }
      actions={<PersonBadge name={person.displayName} color={person.color} />}
    >
      {captureId ? (
        <CaptureReview captureId={captureId} onDone={() => navigate('/labs')} />
      ) : (
        <div className="stack lab-import">
          <p className="small muted">{t('import.intro')}</p>
          <div className="field-row">
            <Field label={t('import.labName')}>
              <Input value={labName} onChange={(e) => setLabName(e.target.value)} maxLength={200} />
            </Field>
          </div>
          <FileDrop onFiles={choose} accept={ACCEPT} multiple={false} label={t('import.drop')} hint={t('import.dropHint')} />
          {runPreview.isPending && <LoadingLine label={t('import.reading')} />}
          {runPreview.error && <p className="field-error" role="alert">{labErrorMessage(runPreview.error, t)}</p>}
          {preview && file && (
            <>
              <KeyValue
                items={[
                  [t('import.file'), file.name],
                  [t('import.format'), t(`import.formats.${preview.format}`)],
                  [t('import.rows'), String(preview.rowCount)],
                  [t('import.values'), String(items.length)],
                  [t('import.dates'), preview.dates.map((d) => formatDate(d)).join(', ') || '–'],
                ]}
              />
              {preview.ignoredColumns.length > 0 && (
                <p className="note-strip">
                  <span>{t('import.ignored', { columns: preview.ignoredColumns.join(', ') })}</span>
                </p>
              )}
              {preview.warnings.map((w) => (
                <Badge key={w} tone="info">
                  {t(`import.warnings.${w}`, { defaultValue: w })}
                </Badge>
              ))}
              {mapping && <MappingEditor preview={preview} mapping={mapping} onChange={setMapping} />}
              {!mapping && preview.headers.length > 0 && (
                <Button
                  onClick={() => setMapping({ name: preview.headers[0], unit: null, reference: null, flag: null, value: null, date: null, valueColumns: {}, defaultDate: null })}
                >
                  {t('import.startMapping')}
                </Button>
              )}
              <div className="row wrap">
                <Button busy={runPreview.isPending} onClick={() => runPreview.mutate({ file, mapping })}>
                  {t('import.refresh')}
                </Button>
                <span className="spacer" />
                <Button variant="primary" busy={createCapture.isPending} disabled={items.length === 0} onClick={() => createCapture.mutate()}>
                  {t('import.toReview', { count: items.length })}
                </Button>
              </div>
              {createCapture.error && <p className="field-error" role="alert">{labErrorMessage(createCapture.error, t)}</p>}
              {items.length > 0 && (
                <LabReportReviewer
                  readOnly
                  captureId="preview"
                  kind="labs.lab_report"
                  payload={preview.payload}
                  checks={preview.checks}
                  onChange={() => undefined}
                />
              )}
            </>
          )}
        </div>
      )}
    </Page>
  )
}
