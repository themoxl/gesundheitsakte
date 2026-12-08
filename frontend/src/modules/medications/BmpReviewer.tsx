/**
 * Review components for the capture kinds `medications.bmp` (barcode, deterministic) and
 * `medications.plan_photo` (AI reading of a printed plan). Payload keys are snake_case (backend pydantic
 * models). AI-read values are dashed violet (`Field ki`) until the human edits them; Enter alone never
 * confirms (the review queue applies on an explicit click).
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Checkbox, Field, Input, Select } from '@/core/ui'

export interface ReviewItem {
  include?: boolean
  action?: 'create' | 'update' | 'skip'
  match_medication_id?: string | null
  page?: number | null
  section_title?: string | null
  pzn?: string | null
  name?: string | null
  name_source?: 'plan' | 'pzn_cache' | 'user' | 'photo' | null
  form?: string | null
  strength?: string | null
  ingredients?: Array<{ name: string; strength?: string | null }>
  morning?: string | null
  midday?: string | null
  evening?: string | null
  night?: string | null
  dosage_text?: string | null
  weekday?: number | null
  unit?: string | null
  instructions?: string | null
  reason?: string | null
  note?: string | null
  as_needed?: boolean
}

const SLOTS = ['morning', 'midday', 'evening', 'night'] as const

function itemSchedule(item: ReviewItem): string {
  if (item.dosage_text && !SLOTS.some((s) => item[s])) return item.dosage_text
  if (!SLOTS.some((s) => item[s])) return ''
  return SLOTS.map((s) => item[s] || '0').join('-') + (item.unit ? ` ${item.unit}` : '')
}

function ItemChecks({ checks, index }: { checks: CaptureReviewerProps['checks']; index: number }) {
  const relevant = checks.filter((c) => c.item?.startsWith(`/items/${index}/`) && c.status !== 'ok')
  if (relevant.length === 0) return null
  return (
    <div className="row wrap med-review-checks">
      {relevant.map((c, i) => (
        <Badge key={`${c.rule}-${i}`} tone="warn">
          {c.status === 'fail' && <span aria-hidden="true">!</span>} {c.message}
        </Badge>
      ))}
    </div>
  )
}

export function CaptureItemsEditor({
  items,
  checks,
  onChange,
  ai,
}: {
  items: ReviewItem[]
  checks: CaptureReviewerProps['checks']
  onChange: (items: ReviewItem[]) => void
  /** Values come from an AI reading (plan photo): mark fields until edited. */
  ai: boolean
}) {
  const { t } = useTranslation('medications')
  const [edited, setEdited] = useState<Set<string>>(() => new Set())
  const update = (index: number, patch: Partial<ReviewItem>, field: string) => {
    const next = items.slice()
    next[index] = { ...items[index], ...patch }
    onChange(next)
    setEdited((set) => new Set(set).add(`${index}:${field}`))
  }
  const isKi = (index: number, field: string, item: ReviewItem) =>
    field === 'name' ? item.name_source === 'photo' && !edited.has(`${index}:name`) : ai && !edited.has(`${index}:${field}`)

  return (
    <ol className="med-review-items">
      {items.map((item, index) => {
        const included = item.include !== false && item.action !== 'skip'
        return (
          <li key={index} className="card med-review-item" data-included={included}>
            <div className="row wrap med-review-head">
              <Checkbox
                label={t('bmp.include')}
                checked={included}
                onChange={(e) => update(index, { include: e.target.checked, action: e.target.checked ? (item.match_medication_id ? 'update' : 'create') : 'skip' }, 'include')}
              />
              {item.section_title && <Badge tone="neutral">{item.section_title}</Badge>}
              {item.page ? <span className="muted tiny">{t('bmp.page', { page: item.page })}</span> : null}
              {item.pzn && <span className="mono tiny">PZN {item.pzn}</span>}
            </div>
            <Field
              label={t('fields.name')}
              ki={isKi(index, 'name', item)}
              hint={item.name_source ? t(`bmp.nameSource.${item.name_source}`) : undefined}
            >
              <Input
                value={item.name ?? ''}
                placeholder={t('bmp.namePlaceholder')}
                disabled={!included}
                onChange={(e) => update(index, { name: e.target.value, name_source: 'user' }, 'name')}
              />
            </Field>
            {ai ? (
              <div className="med-slots">
                {SLOTS.map((slot) => (
                  <Field key={slot} label={t(`fields.${slot}`)} ki={isKi(index, slot, item)}>
                    <Input
                      value={item[slot] ?? ''}
                      className="med-slot"
                      disabled={!included}
                      onChange={(e) => update(index, { [slot]: e.target.value } as Partial<ReviewItem>, slot)}
                    />
                  </Field>
                ))}
                <Field label={t('fields.unit')} ki={isKi(index, 'unit', item)}>
                  <Input value={item.unit ?? ''} disabled={!included} onChange={(e) => update(index, { unit: e.target.value }, 'unit')} />
                </Field>
              </div>
            ) : (
              <p className="small">
                <span className="muted">{t('fields.schedule')}: </span>
                <span className="mono">{itemSchedule(item) || t('bmp.noSchedule')}</span>
              </p>
            )}
            <p className="small muted">
              {[item.strength, item.form, item.instructions, item.reason && `${t('fields.reason')}: ${item.reason}`]
                .filter(Boolean)
                .join(' · ')}
            </p>
            {included && item.match_medication_id && (
              <Field label={t('bmp.action')}>
                <Select
                  value={item.action ?? 'create'}
                  onChange={(e) => update(index, { action: e.target.value as ReviewItem['action'] }, 'action')}
                  options={(['update', 'create'] as const).map((a) => ({ value: a, label: t(`bmp.actions.${a}`) }))}
                />
              </Field>
            )}
            <ItemChecks checks={checks} index={index} />
          </li>
        )
      })}
    </ol>
  )
}

function WholeChecks({ checks }: { checks: CaptureReviewerProps['checks'] }) {
  const relevant = checks.filter((c) => !c.item)
  if (relevant.length === 0) return null
  return (
    <div className="row wrap">
      {relevant.map((c, i) => (
        <Badge key={`${c.rule}-${i}`} tone={c.status === 'ok' ? 'ok' : 'warn'}>
          {c.status === 'fail' && <span aria-hidden="true">!</span>} {c.message}
        </Badge>
      ))}
    </div>
  )
}

export function BmpReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('medications')
  const items = (payload.items as ReviewItem[] | undefined) ?? []
  const notes = (payload.notes as string[] | undefined) ?? []
  const printedAt = payload.printed_at as string | null | undefined
  const author = payload.author_name as string | null | undefined
  const patient = payload.patient_name as string | null | undefined
  const allergies = payload.allergies_text as string | null | undefined
  return (
    <div className="stack med-review">
      <dl className="kv">
        {author && (
          <>
            <dt>{t('bmp.issuer')}</dt>
            <dd>{author}</dd>
          </>
        )}
        {printedAt && (
          <>
            <dt>{t('bmp.printedAt')}</dt>
            <dd>{formatDate(printedAt)}</dd>
          </>
        )}
        {patient && (
          <>
            <dt>{t('bmp.patient')}</dt>
            <dd>{patient}</dd>
          </>
        )}
      </dl>
      <WholeChecks checks={checks} />
      {allergies && <p className="note-strip">{t('bmp.allergies', { text: allergies })}</p>}
      <h4>{t('bmp.itemsTitle')}</h4>
      <CaptureItemsEditor items={items} checks={checks} ai={false} onChange={(next) => onChange({ ...payload, items: next })} />
      {notes.length > 0 && (
        <section>
          <h4>{t('bmp.notes')}</h4>
          <ul className="small">
            {notes.map((note, i) => (
              <li key={i}>{note}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

export function PlanPhotoReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('medications')
  const items = (payload.items as ReviewItem[] | undefined) ?? []
  return (
    <div className="stack med-review">
      <p className="note-strip ki">{t('bmp.kiNote')}</p>
      <WholeChecks checks={checks} />
      <CaptureItemsEditor items={items} checks={checks} ai onChange={(next) => onChange({ ...payload, items: next })} />
    </div>
  )
}
