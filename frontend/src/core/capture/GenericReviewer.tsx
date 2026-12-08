/**
 * Generic reviewer for capture kinds without a module reviewer: rendered from the payload JSON schema.
 * Objects -> labelled fields, arrays of objects -> a table (one input per cell), arrays of primitives -> a list,
 * enum -> select, boolean -> checkbox, number -> text input with decimal comma, date -> date input.
 * Every leaf carries its JSON pointer (`data-pointer`) for keyboard focus, checks, source marks and Thea.
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Button, cx, IconButton } from '@/core/ui'
import { useCaptureReview } from './ReviewContext'
import {
  childPointer,
  formatNumberInput,
  labelOf,
  parseNumber,
  schemaType,
  setAt,
  unwrap,
  type FieldType,
  type JsonSchema,
} from './schema'

export interface GenericReviewerProps extends CaptureReviewerProps {
  /** Payload JSON schema of the kind (GET /api/v1/capture/schemas -> jsonSchema) */
  schema: JsonSchema
  readOnly?: boolean
}

const LONG_TEXT_KEYS = /(note|notes|text|summary|description|comment|befund|bemerkung|hinweis)$/i

export function GenericReviewer({ schema, payload, onChange, readOnly }: GenericReviewerProps) {
  const { t } = useTranslation('capture')
  const props = (unwrap(schema, schema).schema.properties ?? {}) as Record<string, unknown>
  if (Object.keys(props).length === 0) return <p className="muted small">{t('review.noSchema')}</p>
  const update = (pointer: string, value: unknown) => onChange(setAt(payload, pointer, value))
  return (
    <div className="rev-form">
      <ObjectFields root={schema} raw={schema} value={payload} pointer="" update={update} readOnly={readOnly} />
    </div>
  )
}

interface NodeProps {
  root: JsonSchema
  raw: unknown
  value: unknown
  pointer: string
  update: (pointer: string, value: unknown) => void
  readOnly?: boolean
}

function ObjectFields({ root, raw, value, pointer, update, readOnly }: NodeProps) {
  const { schema } = unwrap(raw, root)
  const props = (schema.properties ?? {}) as Record<string, unknown>
  const data = (value && typeof value === 'object' && !Array.isArray(value) ? value : {}) as Record<string, unknown>
  return (
    <>
      {Object.entries(props).map(([key, sub]) => (
        <Node key={key} root={root} raw={sub} value={data[key]} pointer={childPointer(pointer, key)} keyName={key} update={update} readOnly={readOnly} />
      ))}
    </>
  )
}

function Node(props: NodeProps & { keyName: string; compact?: boolean }) {
  const { root, raw, value, pointer, keyName, update, readOnly, compact } = props
  const { schema, nullable } = unwrap(raw, root)
  const type = schemaType(schema)
  const label = labelOf(schema, keyName)
  if (type === 'object') {
    return (
      <fieldset className="rev-group">
        <legend>{label}</legend>
        <ObjectFields root={root} raw={schema} value={value} pointer={pointer} update={update} readOnly={readOnly} />
      </fieldset>
    )
  }
  if (type === 'array') {
    const items = unwrap(schema.items, root)
    const rows = Array.isArray(value) ? value : []
    if (schemaType(items.schema) === 'object') {
      return <ObjectTable root={root} itemsRaw={schema.items} label={label} rows={rows} pointer={pointer} update={update} readOnly={readOnly} />
    }
    return <PrimitiveList root={root} itemsRaw={schema.items} label={label} rows={rows} pointer={pointer} update={update} readOnly={readOnly} />
  }
  return (
    <LeafField
      pointer={pointer}
      keyName={keyName}
      label={label}
      schema={schema}
      type={type}
      nullable={nullable}
      value={value}
      compact={compact}
      readOnly={readOnly}
      onValue={(next) => update(pointer, next)}
    />
  )
}

function ObjectTable({
  root,
  itemsRaw,
  label,
  rows,
  pointer,
  update,
  readOnly,
}: {
  root: JsonSchema
  itemsRaw: unknown
  label: string
  rows: unknown[]
  pointer: string
  update: (pointer: string, value: unknown) => void
  readOnly?: boolean
}) {
  const { t } = useTranslation('capture')
  const itemSchema = unwrap(itemsRaw, root).schema
  const columns = Object.entries((itemSchema.properties ?? {}) as Record<string, unknown>)
  return (
    <section className="rev-table" aria-label={label}>
      <h4 className="rev-table-title">
        {label} <span className="muted tiny">({rows.length})</span>
      </h4>
      <div className="table-wrap">
        <table className="table dense">
          <thead>
            <tr>
              {columns.map(([key, sub]) => (
                <th key={key} scope="col">
                  {labelOf(unwrap(sub, root).schema, key)}
                </th>
              ))}
              {!readOnly && <th className="rev-col-action" aria-hidden="true" />}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const rowPointer = childPointer(pointer, index)
              const data = (row && typeof row === 'object' ? row : {}) as Record<string, unknown>
              return (
                <tr key={index}>
                  {columns.map(([key, sub]) => (
                    <td key={key} className="rev-cell">
                      <Node root={root} raw={sub} value={data[key]} pointer={childPointer(rowPointer, key)} keyName={key} update={update} readOnly={readOnly} compact />
                    </td>
                  ))}
                  {!readOnly && (
                    <td className="rev-col-action">
                      <IconButton
                        icon="trash"
                        label={t('review.removeRow', { n: index + 1 })}
                        onClick={() => update(pointer, rows.filter((_, i) => i !== index))}
                      />
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="muted small">{t('review.noRows')}</p>}
      {!readOnly && (
        <Button size="small" icon="plus" variant="ghost" onClick={() => update(pointer, [...rows, {}])}>
          {t('review.addRow')}
        </Button>
      )}
    </section>
  )
}

function PrimitiveList({
  root,
  itemsRaw,
  label,
  rows,
  pointer,
  update,
  readOnly,
}: {
  root: JsonSchema
  itemsRaw: unknown
  label: string
  rows: unknown[]
  pointer: string
  update: (pointer: string, value: unknown) => void
  readOnly?: boolean
}) {
  const { t } = useTranslation('capture')
  const { schema, nullable } = unwrap(itemsRaw, root)
  const type = schemaType(schema)
  return (
    <fieldset className="rev-group">
      <legend>{label}</legend>
      {rows.map((row, index) => (
        <div key={index} className="rev-list-row">
          <LeafField
            pointer={childPointer(pointer, index)}
            keyName={String(index)}
            label={`${label} ${index + 1}`}
            schema={schema}
            type={type}
            nullable={nullable}
            value={row}
            readOnly={readOnly}
            onValue={(next) => update(childPointer(pointer, index), next)}
          />
          {!readOnly && (
            <IconButton icon="trash" label={t('review.removeRow', { n: index + 1 })} onClick={() => update(pointer, rows.filter((_, i) => i !== index))} />
          )}
        </div>
      ))}
      {!readOnly && (
        <Button size="small" icon="plus" variant="ghost" onClick={() => update(pointer, [...rows, type === 'number' || type === 'integer' ? null : ''])}>
          {t('review.addEntry')}
        </Button>
      )}
    </fieldset>
  )
}

export interface LeafFieldProps {
  pointer: string
  keyName: string
  label: string
  schema: JsonSchema
  type: FieldType
  nullable: boolean
  value: unknown
  onValue: (value: unknown) => void
  compact?: boolean
  readOnly?: boolean
}

/** One reviewed value: `.field` (+ `.is-ki` while unverified, `.is-confirmed` after confirmation), checks, source. */
export function LeafField({ pointer, keyName, label, schema, type, nullable, value, onValue, compact, readOnly }: LeafFieldProps) {
  const { t, i18n } = useTranslation('capture')
  const review = useCaptureReview()
  const id = useId()
  const focused = review.focusedPointer === pointer
  const unverified = review.isUnverified(pointer)
  const confirmed = review.aiExtracted && review.isConfirmed(pointer)
  const checks = review.checksFor(pointer)
  const problems = checks.filter((c) => c.status !== 'ok')
  const source = checks.find((c) => c.rule === 'value_in_text' && c.status === 'ok' && c.pageNo)
  const set = (next: unknown) => {
    review.edited(pointer)
    onValue(next)
  }
  let control: ReactNode
  const disabled = readOnly || review.readOnly
  if (type === 'boolean') {
    control = <input id={id} type="checkbox" checked={value === true} disabled={disabled} onChange={(e) => set(e.target.checked)} />
  } else if (Array.isArray(schema.enum)) {
    const options = (schema.enum as unknown[]).map((v) => String(v))
    control = (
      <select id={id} className="input" value={value === null || value === undefined ? '' : String(value)} disabled={disabled} onChange={(e) => set(e.target.value === '' ? null : e.target.value)}>
        {(nullable || value === null || value === undefined) && <option value="">–</option>}
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    )
  } else if (type === 'number' || type === 'integer') {
    control = <NumberInput id={id} value={value} integer={type === 'integer'} lang={i18n.language} disabled={disabled} onValue={set} />
  } else if (schema.format === 'date') {
    control = <input id={id} type="date" className="input" value={typeof value === 'string' ? value.slice(0, 10) : ''} disabled={disabled} onChange={(e) => set(e.target.value || (nullable ? null : ''))} />
  } else if (!compact && (LONG_TEXT_KEYS.test(keyName) || (typeof schema.maxLength === 'number' && schema.maxLength > 200))) {
    control = <textarea id={id} className="input" rows={3} value={value === null || value === undefined ? '' : String(value)} disabled={disabled} onChange={(e) => set(e.target.value || (nullable ? null : ''))} />
  } else {
    control = <input id={id} className="input" value={value === null || value === undefined ? '' : String(value)} disabled={disabled} onChange={(e) => set(e.target.value === '' && nullable ? null : e.target.value)} />
  }
  return (
    <div
      className={cx('field rev-field', compact && 'rev-compact', unverified && 'is-ki', confirmed && 'is-confirmed')}
      data-pointer={pointer}
      data-thea-ref={`capture_field:${review.captureId}:${pointer}`}
      aria-current={focused ? 'true' : undefined}
      tabIndex={-1}
      onFocus={() => review.focus(pointer)}
    >
      <label htmlFor={id} className={compact ? 'sr-only' : undefined}>
        {label}
      </label>
      {control}
      {(problems.length > 0 || source || (confirmed && !compact)) && (
        <div className="rev-field-meta">
          {problems.map((check) => (
            <Badge key={`${check.rule}-${check.status}`} tone="warn" title={check.message}>
              {check.status === 'fail' ? '! ' : ''}
              {check.message || t(`rules.${check.rule}`, { defaultValue: check.rule })}
            </Badge>
          ))}
          {source && (
            <button
              type="button"
              className="field-source"
              title={t('review.sourceHint')}
              onClick={(e) => {
                e.stopPropagation()
                review.showPage(source.pageNo ?? 1)
              }}
            >
              {t('review.page', { page: source.pageNo })}
            </button>
          )}
          {confirmed && !compact && <span className="rev-confirmed tiny">{t('review.confirmed')}</span>}
        </div>
      )}
    </div>
  )
}

function NumberInput({
  id,
  value,
  integer,
  lang,
  disabled,
  onValue,
}: {
  id: string
  value: unknown
  integer: boolean
  lang: string
  disabled?: boolean
  onValue: (value: number | null) => void
}) {
  const [text, setText] = useState(() => formatNumberInput(value, lang))
  const [invalid, setInvalid] = useState(false)
  const last = useRef(value)
  useEffect(() => {
    if (value === last.current) return
    last.current = value
    const parsed = parseNumber(text, integer)
    if (parsed !== value && !(parsed === null && (value === null || value === undefined))) {
      setText(formatNumberInput(value, lang))
      setInvalid(false)
    }
  }, [value, text, integer, lang])
  return (
    <input
      id={id}
      className="input num"
      inputMode="decimal"
      value={text}
      disabled={disabled}
      aria-invalid={invalid || undefined}
      onChange={(e) => {
        setText(e.target.value)
        const parsed = parseNumber(e.target.value, integer)
        if (parsed === undefined) {
          setInvalid(true)
          return
        }
        setInvalid(false)
        last.current = parsed
        onValue(parsed)
      }}
    />
  )
}
