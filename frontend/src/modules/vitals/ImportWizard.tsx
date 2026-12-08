/**
 * Table import wizard (XLSX/XLS/CSV): 1. choose file -> 2. check the detected layout and column mapping,
 * preview (new / duplicate / error rows) -> 3. import. The two blood-pressure layouts (device export, diary
 * with morning/evening columns) are detected by the backend; every column can be remapped.
 */
import type { TFunction } from 'i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { Badge, Button, EmptyState, Field, FileDrop, Input, LoadingLine, Select, Table, type Column } from '@/core/ui'
import {
  browserTimezone,
  commitImport,
  invalidateVitals,
  previewImport,
  vitalsError,
  type ColumnMap,
  type ImportField,
  type ImportOptions,
  type ImportPreview,
  type ImportRecord,
  type ImportRow,
  type VitalSlug,
} from './api'
import { measurementText } from './format'

const FIELDS: ImportField[] = [
  'date',
  'time',
  'datetime',
  'systolic',
  'diastolic',
  'pulse',
  'resting_pulse',
  'weight',
  'temperature',
  'spo2',
  'respiratory_rate',
  'height',
  'bmi',
  'note',
  'device',
]
const VALUE_FIELDS = new Set<ImportField>(['systolic', 'diastolic', 'pulse', 'resting_pulse', 'weight', 'temperature', 'spo2', 'respiratory_rate', 'height', 'bmi'])
const SLOTS = ['morning', 'noon', 'evening', 'night']

type Step = 'file' | 'map' | 'done'

function rowError(code: string, t: TFunction): string {
  const [kind, component] = code.split(':')
  const text = t(`import.errors.${kind}`, { defaultValue: kind })
  return component ? `${text} (${t(`components.${component}`, { defaultValue: component })})` : text
}

function StatusBadge({ row }: { row: ImportRow }) {
  const { t } = useTranslation('vitals')
  if (row.status === 'new') return <Badge tone="ok">{t('import.status.new')}</Badge>
  if (row.status === 'duplicate') return <Badge tone="neutral">{t('import.status.duplicate')}</Badge>
  return <Badge tone="info">{t('import.status.error')}</Badge>
}

function MappingTable({ preview, options, onChange }: { preview: ImportPreview; options: ImportOptions; onChange: (columns: ColumnMap[]) => void }) {
  const { t } = useTranslation('vitals')
  const columns = options.columns ?? []
  const update = (index: number, patch: Partial<ColumnMap>) => onChange(columns.map((c) => (c.index === index ? { ...c, ...patch } : c)))
  return (
    <div className="table-wrap">
      <table className="table dense vit-mapping">
        <caption className="sr-only">{t('import.mapping')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('import.column')}</th>
            <th scope="col">{t('import.sample')}</th>
            <th scope="col">{t('import.field')}</th>
            <th scope="col">{t('import.slot')}</th>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <tr key={column.index}>
              <td>
                <strong>{preview.headers[column.index] || t('import.unnamed', { n: column.index + 1 })}</strong>
              </td>
              <td className="small muted">
                {preview.sample
                  .map((row) => row[column.index])
                  .filter(Boolean)
                  .slice(0, 3)
                  .join(' · ')}
              </td>
              <td>
                <Select
                  aria-label={t('import.fieldFor', { column: preview.headers[column.index] || column.index + 1 })}
                  value={column.field ?? ''}
                  placeholder={t('import.ignore')}
                  options={FIELDS.map((f) => ({ value: f, label: t(`import.fields.${f}`) }))}
                  onChange={(e) => update(column.index, { field: (e.target.value || null) as ImportField | null })}
                />
              </td>
              <td>
                {column.field && VALUE_FIELDS.has(column.field) ? (
                  <Select
                    aria-label={t('import.slotFor', { column: preview.headers[column.index] || column.index + 1 })}
                    value={column.slot ?? ''}
                    placeholder={t('import.noSlot')}
                    options={SLOTS.map((s) => ({ value: s, label: t(`import.slots.${s}`) }))}
                    onChange={(e) => update(column.index, { slot: e.target.value || null })}
                  />
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function ImportWizard({ personId }: { personId: string }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const [step, setStep] = useState<Step>('file')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [options, setOptions] = useState<ImportOptions | null>(null)
  const [dirty, setDirty] = useState(false)
  const [result, setResult] = useState<ImportRecord | null>(null)

  const load = useMutation({
    mutationFn: ({ target, opts }: { target: File; opts: Partial<ImportOptions> | null }) => previewImport(personId, target, opts),
    onSuccess: (data) => {
      setPreview(data)
      setOptions(data.options)
      setDirty(false)
      setStep('map')
    },
  })
  const commit = useMutation({
    mutationFn: () => commitImport(personId, file!, options!),
    onSuccess: async (record) => {
      setResult(record)
      setStep('done')
      await invalidateVitals(queryClient)
    },
  })

  const reset = () => {
    setStep('file')
    setFile(null)
    setPreview(null)
    setOptions(null)
    setResult(null)
    load.reset()
    commit.reset()
  }
  const refresh = (patch: Partial<ImportOptions>) => {
    if (!file || !options) return
    load.mutate({ target: file, opts: { ...options, ...patch } })
  }
  const edit = (patch: Partial<ImportOptions>) => {
    if (!options) return
    setOptions({ ...options, ...patch })
    setDirty(true)
  }

  if (step === 'file') {
    return (
      <div className="stack">
        <FileDrop
          multiple={false}
          accept=".xlsx,.xlsm,.xls,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel"
          label={t('import.dropLabel')}
          hint={t('import.dropHint')}
          disabled={load.isPending}
          onFiles={(files) => {
            const target = files[0]
            if (!target) return
            setFile(target)
            load.mutate({ target, opts: { timezone: browserTimezone() } })
          }}
        />
        {load.isPending && <LoadingLine label={t('import.reading')} />}
        {load.error && (
          <p className="field-error" role="alert">
            {vitalsError(load.error, t)}
          </p>
        )}
        <div className="note-strip">
          <p className="small">{t('import.formatsHint')}</p>
          <ul className="small vit-format-list">
            <li>
              <strong>{t('import.layouts.device')}:</strong> <span className="mono">Datum | Uhrzeit | Systolisch (mmHg) | Diastolisch (mmHg) | Puls (1/min) | Notiz</span>
            </li>
            <li>
              <strong>{t('import.layouts.diary')}:</strong> <span className="mono">Datum | Morgens Sys | Morgens Dia | Morgens Puls | Abends Sys | Abends Dia | Abends Puls</span>
            </li>
          </ul>
        </div>
      </div>
    )
  }

  if (step === 'done' && result) {
    return (
      <div className="stack">
        <EmptyState
          icon="check"
          title={t('import.doneTitle', { count: result.createdCount })}
          text={t('import.doneText', { created: result.createdCount, duplicates: result.duplicateCount, rejected: result.rejectedCount })}
          action={
            <div className="row">
              <Link className="btn primary" to="/vitals">
                {t('import.toOverview')}
              </Link>
              <Button onClick={reset}>{t('import.another')}</Button>
            </div>
          }
        />
      </div>
    )
  }

  if (!preview || !options) return null
  const slotsInUse = Array.from(new Set((options.columns ?? []).map((c) => c.slot).filter((s): s is string => Boolean(s))))
  const rowColumns: Column<ImportRow>[] = [
    { key: 'row', header: t('import.row'), numeric: true, render: (r) => r.row },
    { key: 'at', header: t('fields.at'), render: (r) => (r.at ? formatDateTime(r.at) : '–') },
    { key: 'type', header: t('import.type'), render: (r) => t(`types.${r.type}`) },
    {
      key: 'value',
      header: t('import.value'),
      render: (r) => (Object.values(r.values).some((v) => v !== null) ? measurementText({ type: r.type as VitalSlug, values: r.values }, t) : '–'),
    },
    { key: 'status', header: t('import.statusLabel'), render: (r) => <StatusBadge row={r} /> },
    { key: 'info', header: t('import.info'), render: (r) => <span className="small muted">{[...r.errors.map((e) => rowError(e, t)), r.note ?? ''].filter(Boolean).join(' · ')}</span> },
  ]
  return (
    <div className="stack vit-wizard">
      <div className="row vit-wizard-head">
        <span>
          <strong>{preview.filename}</strong>{' '}
          <Badge tone="accent">{t(`import.layouts.${preview.layout}`)}</Badge>
        </span>
        <span className="spacer" />
        <Button size="small" variant="ghost" onClick={reset}>
          {t('import.otherFile')}
        </Button>
      </div>
      <p className="small muted">{t(`import.layoutHint.${preview.layout}`)}</p>

      <div className="field-row3">
        {preview.sheets.length > 1 && (
          <Field label={t('import.sheet')}>
            <Select
              value={preview.sheet}
              options={preview.sheets.map((s) => ({ value: s, label: s }))}
              onChange={(e) => file && load.mutate({ target: file, opts: { timezone: options.timezone, sheet: e.target.value } })}
            />
          </Field>
        )}
        <Field label={t('import.headerRow')} hint={t('import.headerRowHint')}>
          <Input
            type="number"
            min={1}
            value={(options.headerRow ?? 0) + 1}
            onChange={(e) => {
              const value = Math.max(1, Number(e.target.value) || 1)
              if (file) load.mutate({ target: file, opts: { timezone: options.timezone, sheet: preview.sheet, headerRow: value - 1, columns: null } })
            }}
          />
        </Field>
        <Field label={t('import.dateOrder')}>
          <Select
            value={options.dateOrder}
            options={(['dmy', 'mdy', 'ymd'] as const).map((o) => ({ value: o, label: t(`import.dateOrders.${o}`) }))}
            onChange={(e) => edit({ dateOrder: e.target.value as ImportOptions['dateOrder'] })}
          />
        </Field>
      </div>

      <MappingTable preview={preview} options={options} onChange={(columns) => edit({ columns })} />

      <div className="field-row3">
        {slotsInUse.map((slot) => (
          <Field key={slot} label={t('import.slotTime', { slot: t(`import.slots.${slot}`, { defaultValue: slot }) })}>
            <Input type="time" value={options.slotTimes[slot] ?? options.defaultTime} onChange={(e) => edit({ slotTimes: { ...options.slotTimes, [slot]: e.target.value } })} />
          </Field>
        ))}
        <Field label={t('import.defaultTime')} hint={t('import.defaultTimeHint')}>
          <Input type="time" value={options.defaultTime} onChange={(e) => edit({ defaultTime: e.target.value })} />
        </Field>
      </div>

      <div className="row">
        <Button onClick={() => refresh({})} busy={load.isPending} disabled={!dirty}>
          {t('import.refresh')}
        </Button>
        {dirty && <span className="small muted">{t('import.dirty')}</span>}
      </div>
      {load.error && (
        <p className="field-error" role="alert">
          {vitalsError(load.error, t)}
        </p>
      )}

      <p className="small" aria-live="polite">
        {t('import.counts', { new: preview.counts.new, duplicate: preview.counts.duplicate, error: preview.counts.error })}
      </p>
      <Table<ImportRow>
        caption={t('import.previewTitle')}
        rows={preview.rows}
        rowKey={(r) => `${r.row}-${r.slot ?? ''}-${r.type}`}
        dense
        empty={<EmptyState compact icon="info" title={t('import.noRows')} />}
        columns={rowColumns}
      />
      {preview.counts.total > preview.rows.length && <p className="tiny muted">{t('import.previewLimited', { shown: preview.rows.length, total: preview.counts.total })}</p>}
      {commit.error && (
        <p className="field-error" role="alert">
          {vitalsError(commit.error, t)}
        </p>
      )}
      <div className="row">
        <Button variant="primary" onClick={() => commit.mutate()} busy={commit.isPending} disabled={dirty || preview.counts.new === 0}>
          {t('import.commit', { count: preview.counts.new })}
        </Button>
      </div>
    </div>
  )
}
