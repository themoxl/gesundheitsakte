import { useId, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError, errorMessage } from '@/core/api'
import { Badge, Button, Field, IconButton, LoadingLine, Select, useToast } from '@/core/ui'
import {
  BODY_SIDES,
  isBodySide,
  useBodyAssignments,
  useBodyOverview,
  useSaveBodyAssignments,
  type BodyAssignment,
  type BodyOverview,
  type BodyReference,
} from './api'
import './body.css'

type AssignmentKind = 'area' | 'system'

interface DraftAssignment extends BodyAssignment {
  key: number
  kind: AssignmentKind
}

const emptyAssignment: BodyAssignment = { area: null, system: null, side: null }

function AssignmentRow({
  row,
  index,
  catalog,
  disabled,
  onChange,
  onRemove,
}: {
  row: DraftAssignment
  index: number
  catalog: BodyOverview
  disabled: boolean
  onChange: (row: DraftAssignment) => void
  onRemove: () => void
}) {
  const { t } = useTranslation('body')
  const area = catalog.regions.flatMap((region) => region.areas).find((item) => item.id === row.area)
  return (
    <fieldset className="stack body-assignment-row" disabled={disabled}>
      <legend>{t('assignment.row', { number: index + 1 })}</legend>
      <Field label={t('assignment.target')}>
        <Select
          value={row.kind}
          options={[
            { value: 'area', label: t('assignment.kindArea') },
            { value: 'system', label: t('assignment.kindSystem') },
          ]}
          onChange={(event) => onChange({ ...row, ...emptyAssignment, kind: event.target.value === 'system' ? 'system' : 'area' })}
        />
      </Field>
      {row.kind === 'area' ? (
        <Field label={t('assignment.area')}>
          <select
            className="input"
            value={row.area ?? ''}
            required
            onChange={(event) => onChange({ ...row, area: event.target.value || null, side: null, system: null })}
          >
            <option value="">{t('assignment.chooseArea')}</option>
            {catalog.regions.map((region) => (
              <optgroup key={region.id} label={region.label}>
                {region.areas.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
              </optgroup>
            ))}
          </select>
        </Field>
      ) : (
        <Field label={t('assignment.system')}>
          <Select
            value={row.system ?? ''}
            required
            placeholder={t('assignment.chooseSystem')}
            options={catalog.systems.map((system) => ({ value: system.id, label: system.label }))}
            onChange={(event) => onChange({ ...row, system: event.target.value || null })}
          />
        </Field>
      )}
      {area?.sided && (
        <Field label={t('assignment.side')}>
          <Select
            value={row.side ?? ''}
            placeholder={t('assignment.chooseSide')}
            options={BODY_SIDES.map((side) => ({ value: side, label: t(`sides.${side}`) }))}
            onChange={(event) => onChange({ ...row, side: isBodySide(event.target.value) ? event.target.value : null })}
          />
        </Field>
      )}
      <IconButton icon="trash" label={t('assignment.remove', { number: index + 1 })} onClick={onRemove} />
    </fieldset>
  )
}

export function BodyAssignmentSection(props: BodyReference & { personId: string | null }) {
  return <AssignmentSection key={`${props.refType}:${props.refId}`} {...props} />
}

function AssignmentSection({ refType, refId, personId }: BodyReference & { personId: string | null }) {
  const { t } = useTranslation('body')
  const toast = useToast()
  const titleId = useId()
  const query = useBodyAssignments({ refType, refId })
  const mutation = useSaveBodyAssignments({ refType, refId })
  const [rows, setRows] = useState<DraftAssignment[] | null>(null)
  const [validationError, setValidationError] = useState(false)
  const nextRow = useRef(0)
  const assignments = query.data?.assignments ?? []
  const overview = useBodyOverview(personId, assignments.length > 0 || rows !== null)
  const areas = overview.data?.regions.flatMap((region) => region.areas) ?? []
  const newRow = (assignment = emptyAssignment): DraftAssignment => ({
    ...assignment,
    key: nextRow.current++,
    kind: assignment.area || !assignment.system ? 'area' : 'system',
  })
  const start = () => {
    mutation.reset()
    setValidationError(false)
    setRows((assignments.length ? assignments : [emptyAssignment]).map(newRow))
  }
  const cancel = () => {
    mutation.reset()
    setRows(null)
  }
  const reset = async () => {
    try {
      await mutation.mutateAsync(null)
      setRows(null)
      toast(t('assignment.resetDone'))
    } catch {
      // Mutation error is rendered beside the form.
    }
  }
  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!rows) return
    const values = rows.map(({ area, side, system }) => ({ area, side, system }))
    const unique = new Set(values.map(({ area, side, system }) => `${area ?? ''}:${side ?? ''}:${system ?? ''}`))
    const invalid = values.some(({ area, system }) => !area && !system) || unique.size !== values.length
    setValidationError(invalid)
    if (invalid) return
    try {
      await mutation.mutateAsync(values)
      setRows(null)
      toast(t('assignment.saved'))
    } catch {
      // Mutation error is rendered beside the form.
    }
  }

  if (query.error instanceof ApiError && query.error.status === 404) return null

  return (
    <section className="stack body-assignment" aria-labelledby={titleId}>
      <h3 id={titleId}>{t('assignment.title')}</h3>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <p className="field-error" role="alert">{errorMessage(query.error, t, 'body')}</p>}
      {query.data && !rows && (
        <>
          {assignments.length && personId && overview.isPending ? <LoadingLine label={t('common:state.loading')} /> : assignments.length ? (
            <ul className="body-assignment-list">
              {assignments.map(({ area, side, system }) => {
                const place = areas.find((item) => item.id === area)
                const systemLabel = overview.data?.systems.find((item) => item.id === system)?.label ?? system
                const label = [place?.label ?? area, side && t(`sides.${side}`), system !== place?.system && systemLabel]
                  .filter(Boolean)
                  .join(' · ')
                return <li key={`${area}:${side}:${system}`}><Badge tone="neutral">{label}</Badge></li>
              })}
            </ul>
          ) : (
            <p className="muted">{t(query.data.origin === 'manual' ? 'assignment.manualEmpty' : 'assignment.empty')}</p>
          )}
          {assignments.length > 0 && query.data.origin === 'derived' && <p className="tiny muted">{t('assignment.auto')}</p>}
          {query.data.canWrite && personId && (
            <Button icon="pencil" size="small" onClick={start}>{t('assignment.edit')}</Button>
          )}
        </>
      )}
      {rows && overview.isPending && <LoadingLine label={t('common:state.loading')} />}
      {rows && overview.error && <p className="field-error" role="alert">{errorMessage(overview.error, t, 'body')}</p>}
      {rows && !overview.data && <Button size="small" variant="ghost" onClick={cancel}>{t('assignment.cancel')}</Button>}
      {rows && overview.data && query.data?.canWrite && (
        <form className="stack" onSubmit={(event) => void save(event)}>
          {rows.map((row, index) => (
            <AssignmentRow
              key={row.key}
              row={row}
              index={index}
              catalog={overview.data}
              disabled={mutation.isPending}
              onChange={(value) => setRows((current) => current?.map((item) => item.key === row.key ? value : item) ?? null)}
              onRemove={() => setRows((current) => current?.filter((item) => item.key !== row.key) ?? null)}
            />
          ))}
          <Button icon="plus" size="small" disabled={mutation.isPending} onClick={() => {
            const row = newRow()
            setRows((current) => [...(current ?? []), row])
          }}>{t('assignment.add')}</Button>
          {validationError && <p className="field-error" role="alert">{t('assignment.rowsError')}</p>}
          <div className="row wrap">
            <Button type="submit" variant="primary" size="small" busy={mutation.isPending}>{t('assignment.save')}</Button>
            {query.data.origin === 'manual' && (
              <Button size="small" disabled={mutation.isPending} onClick={() => void reset()}>{t('assignment.reset')}</Button>
            )}
            <Button size="small" variant="ghost" disabled={mutation.isPending} onClick={cancel}>{t('assignment.cancel')}</Button>
          </div>
        </form>
      )}
      {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error, t, 'body')}</p>}
    </section>
  )
}
