/** Right sidebar content for one measurement: Details (with edit/delete) and Quelle (where it came from). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { Badge, Button, Dialog, Field, Input, KeyValue, useToast } from '@/core/ui'
import {
  deleteMeasurement,
  getImport,
  invalidateVitals,
  parseDecimal,
  updateMeasurement,
  vitalsError,
  vitalsKeys,
  type Measurement,
  type VitalSlug,
} from './api'
import { displayUnit, formatValue, fromLocalInput, measurementText, sourceLabel, toLocalInput, TYPE_UNIT } from './format'
import { journalCreateUrl, journalEventUrl, type JournalEvent } from './journal'

function componentKeys(slug: VitalSlug): string[] {
  return slug === 'bp' ? ['systolic', 'diastolic', 'pulse'] : ['value']
}

function EditForm({ measurement, onDone }: { measurement: Measurement; onDone: () => void }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const toast = useToast()
  const slug = measurement.type as VitalSlug
  const [at, setAt] = useState(toLocalInput(measurement.at))
  const [note, setNote] = useState(measurement.note ?? '')
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(componentKeys(slug).map((k) => [k, measurement.values[k] === null || measurement.values[k] === undefined ? '' : String(measurement.values[k]).replace('.', ',')])),
  )
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (body: Parameters<typeof updateMeasurement>[1]) => updateMeasurement(measurement.id, body),
    onSuccess: async () => {
      await invalidateVitals(queryClient)
      toast(t('common:state.saved'))
      onDone()
    },
  })
  const submit = () => {
    const parsed: Record<string, number | null> = {}
    for (const key of componentKeys(slug)) {
      const value = parseDecimal(values[key] ?? '')
      if (Number.isNaN(value)) return setError(t('quick.invalidNumber'))
      parsed[key] = value
    }
    setError(null)
    // values are canonical (kg, °C, mmHg …): send them with the canonical unit
    save.mutate({ at: fromLocalInput(at), values: parsed, note: note.trim() || null, unit: slug === 'bp' ? null : (measurement.units.value ?? null) })
  }
  return (
    <form
      className="stack vit-edit"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <Field label={t('fields.at')}>
        <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
      </Field>
      <div className={slug === 'bp' ? 'field-row3' : undefined}>
        {componentKeys(slug).map((key) => (
          <Field key={key} label={slug === 'bp' ? t(`components.${key}`) : `${t(`types.${slug}`)} (${TYPE_UNIT[slug]})`}>
            <Input inputMode="decimal" value={values[key] ?? ''} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <Field label={t('fields.noteOptional')}>
        <Input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      </Field>
      {(error || save.error) && (
        <p className="field-error" role="alert">
          {error ?? vitalsError(save.error, t)}
        </p>
      )}
      <div className="row">
        <Button type="submit" variant="primary" size="small" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <Button size="small" variant="ghost" onClick={onDone}>
          {t('common:actions.cancel')}
        </Button>
      </div>
    </form>
  )
}

export function MeasurementDetails({ measurement, canWrite, onDeleted, journalEvents = [] }: { measurement: Measurement; canWrite: boolean; onDeleted: () => void; journalEvents?: JournalEvent[] }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const slug = measurement.type as VitalSlug
  const remove = useMutation({
    mutationFn: () => deleteMeasurement(measurement.id),
    onSuccess: async () => {
      setConfirm(false)
      await invalidateVitals(queryClient)
      toast(t('common:state.deleted'))
      onDeleted()
    },
  })
  if (editing) return <EditForm measurement={measurement} onDone={() => setEditing(false)} />
  const site = typeof measurement.context?.site === 'string' ? measurement.context.site : null
  const items: Array<[string, string]> = [
    [t('fields.at'), formatDateTime(measurement.at)],
    ...(slug === 'bp'
      ? ([
          [t('components.systolic'), `${formatValue(measurement.values.systolic, 'bp')} mmHg`],
          [t('components.diastolic'), `${formatValue(measurement.values.diastolic, 'bp')} mmHg`],
          [t('components.pulse'), measurement.values.pulse === null || measurement.values.pulse === undefined ? '–' : `${formatValue(measurement.values.pulse, 'pulse')} /min`],
        ] as Array<[string, string]>)
      : ([[t(`types.${slug}`), measurementText(measurement, t)]] as Array<[string, string]>)),
    ...(site ? ([[t('fields.site'), t(`sites.${site}`, { defaultValue: site })]] as Array<[string, string]>) : []),
    [t('fields.note'), measurement.note ?? '–'],
  ]
  return (
    <div className="stack">
      <KeyValue items={items} />
      {!measurement.verified && <Badge tone="ki">{t('details.unverified')}</Badge>}
      {(journalEvents.length > 0 || canWrite) && (
        <div className="stack vit-journal-detail">
          {journalEvents.length > 0 && <>
            <h4 className="eyebrow">{t('journal.atMeasurement')}</h4>
            {journalEvents.map((event) => <Link key={event.id} to={journalEventUrl(event.id)} className="small">{event.title}</Link>)}
          </>}
          {canWrite && <Link className="btn small" to={journalCreateUrl({ startAt: measurement.at, endAt: null })}>{t('journal.markMeasurement')}</Link>}
        </div>
      )}
      {canWrite && (
        <div className="row">
          <Button size="small" icon="pencil" onClick={() => setEditing(true)}>
            {t('common:actions.edit')}
          </Button>
          <Button size="small" variant="danger" icon="trash" onClick={() => setConfirm(true)}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
      <Dialog
        open={confirm}
        title={t('details.deleteTitle')}
        onClose={() => setConfirm(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t('details.deleteText', { value: measurementText(measurement, t), at: formatDateTime(measurement.at) })}</p>
        {remove.error && <p className="field-error">{vitalsError(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export function MeasurementSource({ measurement }: { measurement: Measurement }) {
  const { t } = useTranslation('vitals')
  const importRecord = useQuery({
    queryKey: vitalsKeys.importRecord(measurement.importId ?? ''),
    queryFn: () => getImport(measurement.importId!),
    enabled: Boolean(measurement.importId),
  })
  const adapter = typeof measurement.context?.adapter === 'string' ? measurement.context.adapter : null
  const row = typeof measurement.context?.row === 'number' ? measurement.context.row : null
  const raw = Object.entries(measurement.rawValues)
    .filter(([, value]) => value !== null)
    .map(([key, value]) => `${measurement.type === 'bp' ? `${t(`components.${key}`)} ` : ''}${String(value).replace('.', ',')} ${displayUnit(measurement.rawUnits[key])}`)
    .join(' · ')
  const items: Array<[string, ReactNode]> = [
    [t('source.kind'), sourceLabel(measurement.source, t)],
    ...(adapter ? ([[t('source.adapter'), t(`integrations.adapters.${adapter}`, { defaultValue: adapter })]] as Array<[string, string]>) : []),
    ...(measurement.importId
      ? ([[t('source.file'), importRecord.data ? <Link to="/vitals/import">{importRecord.data.filename}{row ? ` · ${t('source.row', { row })}` : ''}</Link> : '…']] as Array<[string, ReactNode]>)
      : []),
    [t('source.device'), measurement.device ?? '–'],
    [t('source.raw'), raw || '–'],
    [t('source.recordedAt'), formatDateTime(measurement.createdAt)],
  ]
  return (
    <div className="stack">
      <KeyValue items={items} />
      <p className="tiny muted">{t('source.hint')}</p>
    </div>
  )
}
