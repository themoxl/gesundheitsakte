/**
 * Review component for captures of kind `pharmacy.package_photo` (backend PackagePhotoSchema, snake_case payload).
 * Values read by the AI are dashed violet (`Field ki`) until the user edits them; checks are shown per field
 * (`item` = JSON pointer like `/name`). Enter alone never confirms (design.md "Prüf-Warteschlange").
 */
import { useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Checkbox, DateInput, Field, Icon, Input, Select } from '@/core/ui'
import type { ExpiryPrecision } from './api'
import { amountInput, fromApiExpiry, parseAmount, toApiExpiry } from './shared'
import './pharmacy.css'

/** Fields the vision model reads from the photo; `location` and `household` are the user's choice. */
const AI_FIELDS = ['name', 'pzn', 'batch', 'expiry_text', 'expiry', 'expiry_precision', 'quantity', 'unit', 'strength', 'form'] as const
type AiField = (typeof AI_FIELDS)[number]

const text = (value: unknown) => (typeof value === 'string' ? value : '')
const hasValue = (value: unknown) => value !== null && value !== undefined && value !== ''

export function PackagePhotoReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('pharmacy')
  const [edited, setEdited] = useState<Set<string>>(() => new Set())
  const [quantityText, setQuantityText] = useState(() => amountInput(payload.quantity as number | null | undefined))
  const precision: ExpiryPrecision = payload.expiry_precision === 'day' ? 'day' : 'month'

  const update = (changes: Record<string, unknown>) => {
    setEdited((current) => {
      const next = new Set(current)
      for (const key of Object.keys(changes)) next.add(key)
      return next
    })
    onChange({ ...payload, ...changes })
  }

  const isKi = (key: AiField) => {
    if (edited.has(key) || !hasValue(payload[key])) return false
    if (payload.name_from_cache === true && key === 'name') return false
    return true
  }

  const fieldChecks = (key: string) =>
    checks
      .filter((c) => c.item === `/${key}` && c.status !== 'ok')
      .map((c, index) => (
        <Badge key={`${c.rule}-${index}`} tone="warn" className="pha-check">
          <span aria-hidden="true">!</span> {c.message}
        </Badge>
      ))

  const otherChecks = checks.filter((c) => c.status !== 'ok' && (!c.item || !AI_FIELDS.some((key) => c.item === `/${key}`)))

  // Enter in a single-line field must not submit a surrounding form (Strg+Enter is the review queue's shortcut)
  const blockEnter = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' && !event.ctrlKey && !event.metaKey && event.target instanceof HTMLInputElement) {
      event.preventDefault()
    }
  }

  const textField = (key: AiField, label: string, options: { mono?: boolean; maxLength?: number; hint?: string } = {}) => (
    <div className="pha-review-field">
      <Field label={label} ki={isKi(key)} hint={options.hint}>
        <Input
          value={text(payload[key])}
          onChange={(e) => update({ [key]: e.target.value || null })}
          maxLength={options.maxLength}
          className={options.mono ? 'mono' : undefined}
        />
      </Field>
      {fieldChecks(key)}
    </div>
  )

  const changePrecision = (next: ExpiryPrecision) => {
    const iso = typeof payload.expiry === 'string' ? payload.expiry : null
    update({ expiry_precision: next, expiry: iso })
  }

  return (
    <div className="stack pha-review" onKeyDown={blockEnter}>
      <div className="note-strip ki pha-review-hint">
        <Icon name="sparkle" />
        <p>{t('reviewer.kiHint')}</p>
      </div>
      {textField('name', t('fields.name'), {
        maxLength: 300,
        hint: payload.name_from_cache === true && !edited.has('name') ? t('reviewer.nameFromCache') : undefined,
      })}
      <div className="field-row">
        {textField('strength', t('fields.strength'), { maxLength: 120 })}
        {textField('form', t('fields.form'), { maxLength: 120 })}
      </div>
      <div className="field-row">
        {textField('pzn', t('fields.pzn'), { mono: true, maxLength: 12 })}
        {textField('batch', t('fields.batch'), { mono: true, maxLength: 40 })}
      </div>
      {textField('expiry_text', t('reviewer.expiryText'), { maxLength: 80, hint: t('reviewer.expiryTextHint') })}
      <div className="field-row">
        <Field label={t('expiry.precision.label')} ki={isKi('expiry_precision')}>
          <Select
            value={precision}
            onChange={(e) => changePrecision(e.target.value as ExpiryPrecision)}
            options={(['month', 'day'] as const).map((value) => ({ value, label: t(`expiry.precision.${value}`) }))}
          />
        </Field>
        <div className="pha-review-field">
          {precision === 'month' ? (
            <Field label={t('fields.expiryMonth')} ki={isKi('expiry')}>
              <Input
                type="month"
                value={fromApiExpiry('month', text(payload.expiry))}
                onChange={(e) => update({ expiry: toApiExpiry('month', e.target.value), expiry_precision: 'month' })}
              />
            </Field>
          ) : (
            <Field label={t('fields.expiryDay')} ki={isKi('expiry')}>
              <DateInput
                value={text(payload.expiry)}
                onValueChange={(value) => update({ expiry: value, expiry_precision: 'day' })}
              />
            </Field>
          )}
          {fieldChecks('expiry')}
        </div>
      </div>
      <div className="field-row">
        <div className="pha-review-field">
          <Field label={t('fields.quantity')} ki={isKi('quantity')}>
            <Input
              value={quantityText}
              inputMode="decimal"
              onChange={(e) => {
                setQuantityText(e.target.value)
                const value = parseAmount(e.target.value)
                if (value !== undefined) update({ quantity: value })
              }}
            />
          </Field>
          {fieldChecks('quantity')}
        </div>
        {textField('unit', t('fields.unit'), { maxLength: 40 })}
      </div>
      <Field label={t('fields.location')}>
        <Input value={text(payload.location)} onChange={(e) => update({ location: e.target.value || null })} maxLength={120} />
      </Field>
      <Checkbox
        label={t('reviewer.household')}
        checked={payload.household === true}
        onChange={(e) => update({ household: e.target.checked })}
      />
      {otherChecks.length > 0 && (
        <div className="row wrap">
          {otherChecks.map((c, index) => (
            <Badge key={`${c.rule}-${index}`} tone="warn">
              {c.status === 'fail' && <span aria-hidden="true">!</span>} {c.message}
            </Badge>
          ))}
        </div>
      )}
    </div>
  )
}
