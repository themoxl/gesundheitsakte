/** Versicherungen und Karten: list (middle), details and form (right sidebar). Numbers are shown as printed. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { Badge, Button, Checkbox, DateInput, Field, Icon, Input, KeyValue, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  createInsurance,
  INSURANCE_KINDS,
  invalidateProfile,
  invalidFields,
  orNull,
  updateInsurance,
  type Insurance,
  type InsuranceKind,
} from './api'
import { DocThumb, DocumentPicker, ExpiryBadge, PhoneLink, WebsiteLink } from './parts'

export function InsuranceList({
  items,
  selectedId,
  onSelect,
}: {
  items: Insurance[]
  selectedId: string | null
  onSelect: (insurance: Insurance) => void
}) {
  const { t } = useTranslation('profile')
  return (
    <ul className="prf-list">
      {items.map((ins) => (
        <li key={ins.id}>
          <button type="button" className="prf-item" aria-current={ins.id === selectedId ? 'true' : undefined} onClick={() => onSelect(ins)}>
            <span className="prf-item-main">
              <span className="prf-item-title">
                <strong>{ins.company}</strong>
                {ins.isPrimary && <Badge tone="accent">{t('insurance.primary')}</Badge>}
                <ExpiryBadge insurance={ins} />
              </span>
              <span className="prf-item-meta">
                {[t(`kind.${ins.kind}`), ins.insuredStatus, ins.tariff].filter(Boolean).join(' · ')}
              </span>
              {(ins.memberNumber || ins.validUntil) && (
                <span className="prf-item-meta">
                  {ins.memberNumber && (
                    <>
                      {t('insurance.memberNumberShort')} <span className="mono">{ins.memberNumber}</span>
                    </>
                  )}
                  {ins.memberNumber && ins.validUntil && ' · '}
                  {ins.validUntil && t('insurance.validUntil', { date: formatDate(ins.validUntil) })}
                </span>
              )}
            </span>
            {(ins.cardFront || ins.cardBack) && (
              <span className="prf-item-side" aria-hidden="true">
                <Icon name="image" />
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

export function InsuranceDetails({
  insurance,
  canWrite,
  onEdit,
  onDelete,
}: {
  insurance: Insurance
  canWrite: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation('profile')
  return (
    <div className="stack">
      <div className="row prf-form-head">
        <h3>{insurance.company}</h3>
        <span className="row">
          {insurance.isPrimary && <Badge tone="accent">{t('insurance.primary')}</Badge>}
          <ExpiryBadge insurance={insurance} />
        </span>
      </div>
      {insurance.memberNumberHint && (
        <div className="note-strip info">
          <Icon name="info" />
          <p>{t(`insurance.hint.${insurance.memberNumberHint}`)}</p>
        </div>
      )}
      <KeyValue
        items={[
          [t('fields.kind'), t(`kind.${insurance.kind}`)],
          [t('fields.memberNumber'), insurance.memberNumber ? <span className="mono">{insurance.memberNumber}</span> : null],
          [t('fields.cardNumber'), insurance.cardNumber ? <span className="mono">{insurance.cardNumber}</span> : null],
          [t('fields.ikNumber'), insurance.ikNumber ? <span className="mono">{insurance.ikNumber}</span> : null],
          [t('fields.tariff'), insurance.tariff],
          [t('fields.insuredStatus'), insurance.insuredStatus],
          [t('fields.validFrom'), insurance.validFrom ? formatDate(insurance.validFrom) : null],
          [t('fields.validUntil'), insurance.validUntil ? formatDate(insurance.validUntil) : null],
          [t('fields.phone'), insurance.phone ? <PhoneLink phone={insurance.phone} /> : null],
          [t('fields.website'), insurance.website ? <WebsiteLink website={insurance.website} /> : null],
          [t('fields.note'), insurance.note],
        ]}
      />
      {(insurance.cardFront || insurance.cardBack) && (
        <div className="prf-thumbs">
          {insurance.cardFront && <DocThumb doc={insurance.cardFront} caption={t('fields.cardFront')} large />}
          {insurance.cardBack && <DocThumb doc={insurance.cardBack} caption={t('fields.cardBack')} large />}
        </div>
      )}
      {canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          <Button variant="danger" icon="trash" onClick={onDelete}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
    </div>
  )
}

interface InsuranceState {
  kind: InsuranceKind
  company: string
  memberNumber: string
  cardNumber: string
  ikNumber: string
  tariff: string
  insuredStatus: string
  validFrom: string | null
  validUntil: string | null
  phone: string
  website: string
  note: string
  isPrimary: boolean
  cardFrontDocumentId: string | null
  cardBackDocumentId: string | null
}

function initialState(insurance: Insurance | null, suggestPrimary: boolean): InsuranceState {
  return {
    kind: insurance?.kind ?? 'gkv',
    company: insurance?.company ?? '',
    memberNumber: insurance?.memberNumber ?? '',
    cardNumber: insurance?.cardNumber ?? '',
    ikNumber: insurance?.ikNumber ?? '',
    tariff: insurance?.tariff ?? '',
    insuredStatus: insurance?.insuredStatus ?? '',
    validFrom: insurance?.validFrom ?? null,
    validUntil: insurance?.validUntil ?? null,
    phone: insurance?.phone ?? '',
    website: insurance?.website ?? '',
    note: insurance?.note ?? '',
    isPrimary: insurance?.isPrimary ?? suggestPrimary,
    cardFrontDocumentId: insurance?.cardFront?.id ?? null,
    cardBackDocumentId: insurance?.cardBack?.id ?? null,
  }
}

export interface InsuranceFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** `null` = create */
  insurance: Insurance | null
  /** Create form: tick "Hauptversicherung" when the person has none yet */
  suggestPrimary?: boolean
  onSaved: (insurance: Insurance) => void
  onCancel: () => void
}

export function InsuranceForm({ personId, personName, personColor, insurance, suggestPrimary = false, onSaved, onCancel }: InsuranceFormProps) {
  const { t } = useTranslation('profile')
  const queryClient = useQueryClient()
  const toast = useToast()
  const statusList = useId()
  const [form, setForm] = useState<InsuranceState>(() => initialState(insurance, suggestPrimary))
  const set = (patch: Partial<InsuranceState>) => setForm((f) => ({ ...f, ...patch }))

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        kind: form.kind,
        company: form.company.trim(),
        memberNumber: orNull(form.memberNumber),
        cardNumber: orNull(form.cardNumber),
        ikNumber: orNull(form.ikNumber),
        tariff: orNull(form.tariff),
        insuredStatus: orNull(form.insuredStatus),
        validFrom: form.validFrom,
        validUntil: form.validUntil,
        phone: orNull(form.phone),
        website: orNull(form.website),
        note: orNull(form.note),
        isPrimary: form.isPrimary,
        cardFrontDocumentId: form.cardFrontDocumentId,
        cardBackDocumentId: form.cardBackDocumentId,
      }
      return insurance ? updateInsurance(insurance.id, body) : createInsurance({ ...body, personId })
    },
    onSuccess: async (saved) => {
      await invalidateProfile(queryClient)
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  const invalid = invalidFields(mutation.error)
  const fieldError = (name: string) => (invalid.has(name) ? t('form.invalid') : undefined)
  const suggestions = t('insurance.statusSuggestions', { returnObjects: true }) as unknown
  const statusOptions = Array.isArray(suggestions) ? (suggestions as string[]) : []

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (form.company.trim()) mutation.mutate()
  }
  const title = t(insurance ? 'insurance.editTitle' : 'insurance.createTitle')

  return (
    <form className="prf-form stack" onSubmit={submit} aria-label={title}>
      <div className="row prf-form-head">
        <h3>{title}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.kind')}>
        <Select
          value={form.kind}
          options={INSURANCE_KINDS.map((k) => ({ value: k, label: t(`kind.${k}`) }))}
          onChange={(e) => set({ kind: e.target.value as InsuranceKind })}
        />
      </Field>
      <Field label={t('fields.company')} error={fieldError('company')}>
        <Input value={form.company} onChange={(e) => set({ company: e.target.value })} required maxLength={200} />
      </Field>
      <Field label={t('fields.memberNumber')} hint={t('fields.memberNumberHint')} error={fieldError('memberNumber')}>
        <Input value={form.memberNumber} onChange={(e) => set({ memberNumber: e.target.value })} maxLength={64} autoComplete="off" spellCheck={false} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.cardNumber')} error={fieldError('cardNumber')}>
          <Input value={form.cardNumber} onChange={(e) => set({ cardNumber: e.target.value })} maxLength={64} autoComplete="off" spellCheck={false} />
        </Field>
        <Field label={t('fields.ikNumber')} error={fieldError('ikNumber')}>
          <Input value={form.ikNumber} onChange={(e) => set({ ikNumber: e.target.value })} maxLength={32} autoComplete="off" inputMode="numeric" />
        </Field>
      </div>
      <div className="field-row">
        <Field label={t('fields.tariff')}>
          <Input value={form.tariff} onChange={(e) => set({ tariff: e.target.value })} maxLength={200} />
        </Field>
        <Field label={t('fields.insuredStatus')} hint={t('fields.insuredStatusHint')}>
          <Input value={form.insuredStatus} onChange={(e) => set({ insuredStatus: e.target.value })} maxLength={120} list={statusList} />
        </Field>
      </div>
      <datalist id={statusList}>
        {statusOptions.map((option) => (
          <option key={option} value={option} />
        ))}
      </datalist>
      <div className="field-row">
        <Field label={t('fields.validFrom')} error={fieldError('validFrom')}>
          <DateInput value={form.validFrom} onValueChange={(validFrom) => set({ validFrom })} />
        </Field>
        <Field label={t('fields.validUntil')} error={fieldError('validUntil')}>
          <DateInput value={form.validUntil} onValueChange={(validUntil) => set({ validUntil })} />
        </Field>
      </div>
      <div className="field-row">
        <Field label={t('fields.phone')}>
          <Input type="tel" value={form.phone} onChange={(e) => set({ phone: e.target.value })} maxLength={64} />
        </Field>
        <Field label={t('fields.website')}>
          <Input value={form.website} onChange={(e) => set({ website: e.target.value })} maxLength={300} inputMode="url" />
        </Field>
      </div>
      <Field label={t('fields.note')}>
        <Textarea rows={2} value={form.note} onChange={(e) => set({ note: e.target.value })} />
      </Field>
      <Checkbox label={t('fields.isPrimary')} checked={form.isPrimary} onChange={(e) => set({ isPrimary: e.target.checked })} />
      <DocumentPicker
        personId={personId}
        label={t('fields.cardFront')}
        value={form.cardFrontDocumentId}
        current={insurance?.cardFront}
        onChange={(cardFrontDocumentId) => set({ cardFrontDocumentId })}
      />
      <DocumentPicker
        personId={personId}
        label={t('fields.cardBack')}
        value={form.cardBackDocumentId}
        current={insurance?.cardBack}
        onChange={(cardBackDocumentId) => set({ cardBackDocumentId })}
      />
      {mutation.error && <p className="field-error">{errorMessage(mutation.error, t, 'profile')}</p>}
      <div className="row">
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t('common:actions.cancel')}
        </Button>
      </div>
    </form>
  )
}
