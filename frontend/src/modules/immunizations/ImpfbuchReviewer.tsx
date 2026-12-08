/**
 * Review component for captures of kind `immunizations.impfbuch_page` (backend ImpfbuchPageSchema).
 * Fields read by AI are dashed violet until the user edits them; check marks come from the server
 * (`/entries/<i>/<field>`). This component only edits the payload via `onChange` - it never applies or
 * confirms anything (the review queue does that on an explicit click; Enter alone never confirms).
 */
import { useQuery } from '@tanstack/react-query'
import { useState, type ReactElement, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Checkbox, DateInput, Field, Input } from '@/core/ui'
import { getCatalog, immunizationKeys, localName } from './api'
import './immunizations.css'

interface Entry {
  administered_on?: string | null
  vaccine_name: string
  batch?: string | null
  provider_text?: string | null
  provider_id?: string | null
  dose_number?: number | null
  targets_text?: string | null
  product_id?: string | null
  targets?: string[]
  include?: boolean
}

type Check = CaptureReviewerProps['checks'][number]
type Control = ReactElement<{ id?: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }>

function CheckBadges({ checks }: { checks: Check[] }) {
  if (checks.length === 0) return null
  return (
    <div className="row wrap imm-checks">
      {checks.map((check, index) => (
        <Badge key={`${check.rule}-${index}`} tone={check.status === 'ok' ? 'ok' : 'warn'}>
          {check.status === 'fail' && <span aria-hidden="true">!</span>} {check.message}
        </Badge>
      ))}
    </div>
  )
}

export function ImpfbuchReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t, i18n } = useTranslation('immunizations')
  const entries = ((payload as { entries?: Entry[] }).entries ?? []) as Entry[]
  const [edited, setEdited] = useState<Set<string>>(() => new Set())
  const catalog = useQuery({ queryKey: immunizationKeys.catalog, queryFn: getCatalog, staleTime: 600_000 })
  const catalogTargets = catalog.data?.targets ?? []

  const checksFor = (pointer: string) => checks.filter((c) => c.item === pointer)
  const touch = (pointer: string) => setEdited((set) => (set.has(pointer) ? set : new Set(set).add(pointer)))
  const update = (index: number, patch: Partial<Entry>, pointer: string) => {
    touch(pointer)
    const next = entries.slice()
    next[index] = { ...entries[index], ...patch }
    onChange({ ...payload, entries: next })
  }
  const setField = (index: number, key: keyof Entry, value: unknown) => {
    const patch: Partial<Entry> = { [key]: value }
    if (key === 'vaccine_name') {
      // a renamed vaccine is matched again by the server; targets follow unless chosen by hand
      patch.product_id = null
      if (!edited.has(`/entries/${index}/targets`)) patch.targets = []
    }
    update(index, patch, `/entries/${index}/${key}`)
  }
  const toggleTarget = (index: number, id: string, on: boolean) => {
    const current = entries[index].targets ?? []
    update(index, { targets: on ? [...current, id] : current.filter((x) => x !== id) }, `/entries/${index}/targets`)
  }
  const field = (pointer: string, label: string, control: Control, hint?: ReactNode) => (
    <div className="imm-review-field">
      <Field label={label} ki={!edited.has(pointer)} hint={hint}>
        {control}
      </Field>
      <CheckBadges checks={checksFor(pointer)} />
    </div>
  )

  return (
    <div className="stack imm-review">
      <CheckBadges checks={checks.filter((c) => !c.item)} />
      {entries.length === 0 && <p className="muted small">{t('reviewer.empty')}</p>}
      {entries.map((entry, index) => {
        const base = `/entries/${index}`
        const included = entry.include !== false
        const chosen = entry.targets ?? []
        return (
          <section
            key={index}
            className="card imm-review-card"
            aria-label={t('reviewer.entry', { n: index + 1 })}
            data-excluded={!included || undefined}
          >
            <div className="row imm-review-head">
              <h3>{t('reviewer.entry', { n: index + 1 })}</h3>
              <span className="spacer" />
              <Checkbox label={t('reviewer.include')} checked={included} onChange={(e) => setField(index, 'include', e.target.checked)} />
            </div>
            <div className="field-row">
              {field(
                `${base}/administered_on`,
                t('fields.administeredOn'),
                <DateInput value={entry.administered_on ?? null} onValueChange={(v) => setField(index, 'administered_on', v)} />,
              )}
              {field(
                `${base}/vaccine_name`,
                t('fields.vaccineName'),
                <Input value={entry.vaccine_name} onChange={(e) => setField(index, 'vaccine_name', e.target.value)} />,
              )}
            </div>
            <div className="field-row">
              {field(
                `${base}/batch`,
                t('fields.batch'),
                <Input className="mono" value={entry.batch ?? ''} onChange={(e) => setField(index, 'batch', e.target.value || null)} />,
              )}
              {field(
                `${base}/dose_number`,
                t('fields.doseNumber'),
                <Input
                  type="number"
                  min={1}
                  max={20}
                  value={entry.dose_number ?? ''}
                  onChange={(e) => setField(index, 'dose_number', e.target.value ? Number(e.target.value) : null)}
                />,
              )}
            </div>
            {field(
              `${base}/provider_text`,
              t('fields.providerText'),
              <Input value={entry.provider_text ?? ''} onChange={(e) => setField(index, 'provider_text', e.target.value || null)} />,
            )}
            <fieldset className={edited.has(`${base}/targets`) ? 'imm-targets' : 'imm-targets is-ki'}>
              <legend>{t('fields.targets')}</legend>
              {entry.targets_text && <p className="field-hint">{t('reviewer.printed', { text: entry.targets_text })}</p>}
              {catalogTargets.length === 0 ? (
                <p className="muted small">{t('hints.noCatalog')}</p>
              ) : (
                <div className="imm-target-grid">
                  {catalogTargets.map((target) => (
                    <Checkbox
                      key={target.id}
                      label={localName(target.names, i18n.language)}
                      checked={chosen.includes(target.id)}
                      onChange={(e) => toggleTarget(index, target.id, e.target.checked)}
                    />
                  ))}
                </div>
              )}
              <CheckBadges checks={checksFor(`${base}/targets`)} />
            </fieldset>
          </section>
        )
      })}
    </div>
  )
}
