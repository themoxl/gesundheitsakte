/**
 * Review component for captures of kind `conditions.arztbrief` (backend ArztbriefSchema).
 * Fields extracted by AI are dashed violet until the user edits them; check marks come from the server
 * (`/diagnoses/<i>/<field>`). This component only edits the payload via `onChange` - it never applies or
 * confirms anything (the review queue does that on an explicit click; Enter alone never confirms).
 */
import { useState, type ReactElement, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Checkbox, DateInput, Field, Input, Select } from '@/core/ui'
import { STATUSES } from './api'
import { IcdAutocomplete } from './IcdAutocomplete'
import './conditions.css'

interface Diagnosis {
  text: string
  icd10_code?: string | null
  status?: string | null
  status_text?: string | null
  onset?: string | null
  resolved?: string | null
  include?: boolean
}

interface ArztbriefPayload {
  document_date?: string | null
  provider_name?: string | null
  provider_id?: string | null
  diagnoses?: Diagnosis[]
}

type Check = CaptureReviewerProps['checks'][number]
type Control = ReactElement<{ id?: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }>

function CheckBadges({ checks }: { checks: Check[] }) {
  if (checks.length === 0) return null
  return (
    <div className="row wrap cond-checks">
      {checks.map((check, index) => (
        <Badge key={`${check.rule}-${index}`} tone={check.status === 'ok' ? 'ok' : 'warn'}>
          {check.status === 'fail' && <span aria-hidden="true">!</span>} {check.message}
        </Badge>
      ))}
    </div>
  )
}

export function ArztbriefReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('conditions')
  const data = payload as ArztbriefPayload
  const diagnoses = data.diagnoses ?? []
  const [edited, setEdited] = useState<Set<string>>(() => new Set())

  const checksFor = (pointer: string) => checks.filter((c) => c.item === pointer)
  const touch = (pointer: string) => setEdited((set) => (set.has(pointer) ? set : new Set(set).add(pointer)))
  const setTop = (key: keyof ArztbriefPayload, value: unknown) => {
    touch(`/${key}`)
    onChange({ ...payload, [key]: value })
  }
  const setItem = (index: number, key: keyof Diagnosis, value: unknown) => {
    touch(`/diagnoses/${index}/${key}`)
    const next = diagnoses.slice()
    next[index] = { ...diagnoses[index], [key]: value }
    onChange({ ...payload, diagnoses: next })
  }
  const field = (pointer: string, label: string, control: Control, hint?: ReactNode) => (
    <div className="cond-review-field">
      <Field label={label} ki={!edited.has(pointer)} hint={hint}>
        {control}
      </Field>
      <CheckBadges checks={checksFor(pointer)} />
    </div>
  )

  const general = checks.filter((c) => !c.item)

  return (
    <div className="stack cond-review">
      <CheckBadges checks={general} />
      <div className="field-row">
        {field(
          '/document_date',
          t('reviewer.documentDate'),
          <DateInput value={data.document_date ?? null} onValueChange={(v) => setTop('document_date', v)} />,
        )}
        {field(
          '/provider_name',
          t('reviewer.provider'),
          <Input value={data.provider_name ?? ''} onChange={(e) => setTop('provider_name', e.target.value || null)} />,
        )}
      </div>
      {diagnoses.length === 0 && <p className="muted small">{t('reviewer.empty')}</p>}
      {diagnoses.map((item, index) => {
        const base = `/diagnoses/${index}`
        const included = item.include !== false
        return (
          <section key={index} className="card cond-review-card" aria-label={t('reviewer.diagnosis', { n: index + 1 })} data-excluded={!included || undefined}>
            <div className="row cond-review-head">
              <h3>{t('reviewer.diagnosis', { n: index + 1 })}</h3>
              <span className="spacer" />
              <Checkbox label={t('reviewer.include')} checked={included} onChange={(e) => setItem(index, 'include', e.target.checked)} />
            </div>
            {field(`${base}/text`, t('fields.displayText'), <Input value={item.text} onChange={(e) => setItem(index, 'text', e.target.value)} />)}
            <div className="field-row">
              {field(
                `${base}/icd10_code`,
                t('fields.icd10Code'),
                <IcdAutocomplete value={item.icd10_code ?? ''} onChange={(v) => setItem(index, 'icd10_code', v || null)} />,
                t('hints.code'),
              )}
              {field(
                `${base}/status`,
                t('fields.status'),
                <Select
                  value={item.status ?? ''}
                  onChange={(e) => setItem(index, 'status', e.target.value || null)}
                  placeholder={t('status.unset')}
                  options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))}
                />,
                item.status_text ? t('reviewer.printed', { text: item.status_text }) : undefined,
              )}
            </div>
            <div className="field-row">
              {field(
                `${base}/onset`,
                t('fields.onset'),
                <Input value={item.onset ?? ''} onChange={(e) => setItem(index, 'onset', e.target.value || null)} />,
                t('hints.partialDate'),
              )}
              {field(
                `${base}/resolved`,
                t('fields.resolved'),
                <Input value={item.resolved ?? ''} onChange={(e) => setItem(index, 'resolved', e.target.value || null)} />,
              )}
            </div>
          </section>
        )
      })}
    </div>
  )
}
