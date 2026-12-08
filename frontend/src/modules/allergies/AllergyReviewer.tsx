/**
 * Review component for captures of kind `allergies.allergiepass` (backend AllergiepassSchema).
 * AI-extracted fields are dashed violet (`ki`) until the user confirms the capture; Enter alone never confirms.
 * Payload keys are snake_case (capture payloads are plain pydantic models).
 */
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Checkbox, DateInput, Field, Input, Select } from '@/core/ui'
import { CATEGORIES } from './api'

interface Entry {
  substance: string
  category: string | null
  reaction: string | null
  severity: string | null
  test_text: string | null
  recorded_on: string | null
  include: boolean
}

type Checks = CaptureReviewerProps['checks']

function CheckBadges({ checks, pointer }: { checks: Checks; pointer: string }) {
  const relevant = checks.filter((c) => c.item === pointer && c.status !== 'ok')
  if (relevant.length === 0) return null
  return (
    <div className="row wrap alg-checks">
      {relevant.map((c) => (
        <Badge key={c.rule} tone="warn">
          {c.status === 'fail' && <span aria-hidden="true">!</span>} {c.message}
        </Badge>
      ))}
    </div>
  )
}

export function AllergyReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('allergies')
  const entries = (payload.entries as Entry[] | undefined) ?? []
  const setTop = (key: string, value: unknown) => onChange({ ...payload, [key]: value })
  const setEntry = (index: number, patch: Partial<Entry>) => {
    const next = entries.slice()
    next[index] = { ...entries[index], ...patch }
    onChange({ ...payload, entries: next })
  }
  const text = (value: string) => (value.trim() ? value : null)

  return (
    <div className="stack alg-reviewer">
      <p className="note-strip ki small">{t('reviewer.kiHint')}</p>
      <div className="field-row">
        <Field label={t('fields.issuedOn')} ki>
          <DateInput value={(payload.issued_on as string | null) ?? null} onValueChange={(v) => setTop('issued_on', v)} />
        </Field>
        <Field label={t('fields.issuer')} ki>
          <Input value={(payload.issuer as string | null) ?? ''} onChange={(e) => setTop('issuer', text(e.target.value))} />
        </Field>
      </div>
      <CheckBadges checks={checks} pointer="/issued_on" />
      <h3>{t('reviewer.entries')}</h3>
      {entries.length === 0 && <p className="muted small">{t('reviewer.none')}</p>}
      {entries.map((entry, index) => {
        const pointer = `/entries/${index}`
        return (
          <fieldset key={index} className="card alg-review-entry" disabled={!entry.include}>
            <legend className="row">
              <span>{t('reviewer.entry', { n: index + 1 })}</span>
              <Checkbox
                label={t('fields.include')}
                checked={entry.include}
                onChange={(e) => setEntry(index, { include: e.target.checked })}
              />
            </legend>
            <Field label={t('fields.substance')} ki>
              <Input value={entry.substance} onChange={(e) => setEntry(index, { substance: e.target.value })} />
            </Field>
            <CheckBadges checks={checks} pointer={`${pointer}/substance`} />
            <Field label={t('fields.category')} ki={entry.category !== null}>
              <Select
                value={entry.category ?? ''}
                placeholder="–"
                onChange={(e) => setEntry(index, { category: e.target.value || null })}
                options={CATEGORIES.map((c) => ({ value: c, label: t(`category.${c}`) }))}
              />
            </Field>
            <CheckBadges checks={checks} pointer={`${pointer}/category`} />
            <div className="field-row">
              <Field label={t('fields.reaction')} ki>
                <Input value={entry.reaction ?? ''} onChange={(e) => setEntry(index, { reaction: text(e.target.value) })} />
              </Field>
              <Field label={t('fields.severity')} ki>
                <Input value={entry.severity ?? ''} onChange={(e) => setEntry(index, { severity: text(e.target.value) })} />
              </Field>
            </div>
            <div className="field-row">
              <Field label={t('fields.testText')} ki>
                <Input value={entry.test_text ?? ''} onChange={(e) => setEntry(index, { test_text: text(e.target.value) })} />
              </Field>
              <Field label={t('fields.recordedOn')} ki>
                <DateInput value={entry.recorded_on} onValueChange={(v) => setEntry(index, { recorded_on: v })} />
              </Field>
            </div>
            <CheckBadges checks={checks} pointer={`${pointer}/recorded_on`} />
          </fieldset>
        )
      })}
    </div>
  )
}
