/**
 * Review component for captures of kind `procedures.befund` (backend BefundSchema).
 * AI-extracted fields are dashed violet (`ki`); the assessment must match the report word for word.
 * Payload keys are snake_case (capture payloads are plain pydantic models). Enter alone never confirms.
 */
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, DateInput, Field, Input, Select, Textarea } from '@/core/ui'
import { KINDS } from './api'

type Checks = CaptureReviewerProps['checks']

function CheckBadges({ checks, pointer }: { checks: Checks; pointer: string }) {
  const relevant = checks.filter((c) => c.item === pointer && c.status !== 'ok')
  if (relevant.length === 0) return null
  return (
    <div className="row wrap proc-checks">
      {relevant.map((c) => (
        <Badge key={c.rule} tone="warn">
          {c.status === 'fail' && <span aria-hidden="true">!</span>} {c.message}
        </Badge>
      ))}
    </div>
  )
}

export function ProcedureReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('procedures')
  const str = (key: string) => (payload[key] as string | null | undefined) ?? ''
  const set = (key: string, value: unknown) => onChange({ ...payload, [key]: value })
  const text = (value: string) => (value.trim() ? value : null)

  return (
    <div className="stack proc-reviewer">
      <p className="note-strip ki small">{t('reviewer.kiHint')}</p>
      <div className="field-row">
        <Field label={t('fields.kind')} ki={Boolean(payload.kind)}>
          <Select
            value={str('kind')}
            placeholder="–"
            onChange={(e) => set('kind', e.target.value || null)}
            options={KINDS.map((k) => ({ value: k, label: t(`kind.${k}`) }))}
          />
        </Field>
        <Field label={t('fields.performedOn')} ki>
          <DateInput value={(payload.performed_on as string | null) ?? null} onValueChange={(v) => set('performed_on', v)} />
        </Field>
      </div>
      <CheckBadges checks={checks} pointer="/kind" />
      <CheckBadges checks={checks} pointer="/performed_on" />
      <Field label={t('fields.title')} ki>
        <Input value={str('title')} onChange={(e) => set('title', text(e.target.value))} />
      </Field>
      <CheckBadges checks={checks} pointer="/title" />
      <div className="field-row">
        <Field label={t('fields.bodyRegion')} ki>
          <Input value={str('body_region')} onChange={(e) => set('body_region', text(e.target.value))} />
        </Field>
        <Field label={t('fields.provider')} ki>
          <Input value={str('provider_name')} onChange={(e) => set('provider_name', text(e.target.value))} />
        </Field>
      </div>
      <Field label={t('fields.indication')} ki>
        <Textarea rows={2} value={str('indication')} onChange={(e) => set('indication', text(e.target.value))} />
      </Field>
      <Field label={t('fields.findingsSummary')} hint={t('hints.findingsSummary')} ki>
        <Textarea rows={6} value={str('findings_summary')} onChange={(e) => set('findings_summary', text(e.target.value))} />
      </Field>
      <CheckBadges checks={checks} pointer="/findings_summary" />
    </div>
  )
}
