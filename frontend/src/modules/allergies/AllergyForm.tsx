/** Create / edit form of an allergy (renders in the right sidebar "Details" tab). Values as recorded. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Button, DateInput, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  allergyKeys,
  CATEGORIES,
  createAllergy,
  invalidFields,
  listProviders,
  STATUSES,
  updateAllergy,
  VERIFICATIONS,
  type Allergy,
  type AllergyCategory,
  type AllergyStatus,
  type AllergyVerification,
} from './api'

interface FormState {
  substance: string
  category: AllergyCategory
  reaction: string
  severity: string
  verification: AllergyVerification
  status: AllergyStatus
  since: string
  recordedOn: string | null
  providerId: string
  providerText: string
  note: string
}

function initialState(allergy: Allergy | null): FormState {
  return {
    substance: allergy?.substance ?? '',
    category: allergy?.category ?? 'medication',
    reaction: allergy?.reaction ?? '',
    severity: allergy?.severity ?? '',
    verification: allergy?.verification ?? 'self_observed',
    status: allergy?.status ?? 'active',
    since: allergy?.since ?? '',
    recordedOn: allergy?.recordedOn ?? null,
    providerId: allergy?.providerId ?? '',
    providerText: allergy?.providerText ?? '',
    note: allergy?.note ?? '',
  }
}

const orNull = (value: string) => (value.trim() ? value.trim() : null)

export interface AllergyFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** `null` = create */
  allergy: Allergy | null
  onSaved: (allergy: Allergy) => void
  onCancel: () => void
}

export function AllergyForm({ personId, personName, personColor, allergy, onSaved, onCancel }: AllergyFormProps) {
  const { t } = useTranslation('allergies')
  const queryClient = useQueryClient()
  const toast = useToast()
  const listId = useId()
  const [form, setForm] = useState<FormState>(() => initialState(allergy))
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((f) => ({ ...f, [key]: value }))
  const providers = useQuery({ queryKey: allergyKeys.providers, queryFn: listProviders, staleTime: 300_000 })

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        substance: form.substance.trim(),
        category: form.category,
        reaction: orNull(form.reaction),
        severity: orNull(form.severity),
        verification: form.verification,
        status: form.status,
        since: orNull(form.since),
        recordedOn: form.recordedOn,
        providerId: form.providerId || null,
        providerText: orNull(form.providerText),
        note: orNull(form.note),
      }
      return allergy ? updateAllergy(allergy.id, body) : createAllergy({ ...body, personId })
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: allergyKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  const invalid = invalidFields(mutation.error)
  const fieldError = (name: string) => (invalid.has(name) ? t('form.invalid') : undefined)
  const suggestions = t('severitySuggestions', { returnObjects: true }) as unknown
  const severityOptions = Array.isArray(suggestions) ? (suggestions as string[]) : []

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!form.substance.trim()) return
    mutation.mutate()
  }

  return (
    <form className="alg-form stack" onSubmit={submit} aria-label={t(allergy ? 'form.editTitle' : 'form.createTitle')}>
      <div className="row alg-form-head">
        <h3>{t(allergy ? 'form.editTitle' : 'form.createTitle')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.substance')} error={fieldError('substance')}>
        <Input value={form.substance} onChange={(e) => set('substance', e.target.value)} required maxLength={200} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.category')}>
          <Select
            value={form.category}
            onChange={(e) => set('category', e.target.value as AllergyCategory)}
            options={CATEGORIES.map((c) => ({ value: c, label: t(`category.${c}`) }))}
          />
        </Field>
        <Field label={t('fields.status')}>
          <Select
            value={form.status}
            onChange={(e) => set('status', e.target.value as AllergyStatus)}
            options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))}
          />
        </Field>
      </div>
      <Field label={t('fields.reaction')} error={fieldError('reaction')}>
        <Textarea rows={2} value={form.reaction} onChange={(e) => set('reaction', e.target.value)} />
      </Field>
      <Field label={t('fields.severity')} hint={t('hints.severity')} error={fieldError('severity')}>
        <Input value={form.severity} onChange={(e) => set('severity', e.target.value)} maxLength={80} list={listId} />
      </Field>
      <datalist id={listId}>
        {severityOptions.map((option) => (
          <option key={option} value={option} />
        ))}
      </datalist>
      <Field label={t('fields.verification')}>
        <Select
          value={form.verification}
          onChange={(e) => set('verification', e.target.value as AllergyVerification)}
          options={VERIFICATIONS.map((v) => ({ value: v, label: t(`verification.${v}`) }))}
        />
      </Field>
      <div className="field-row">
        <Field label={t('fields.since')} hint={t('hints.since')} error={fieldError('since')}>
          <Input value={form.since} onChange={(e) => set('since', e.target.value)} inputMode="numeric" />
        </Field>
        <Field label={t('fields.recordedOn')} error={fieldError('recordedOn')}>
          <DateInput value={form.recordedOn} onValueChange={(v) => set('recordedOn', v)} />
        </Field>
      </div>
      <Field label={t('fields.provider')}>
        <Select
          value={form.providerId}
          onChange={(e) => set('providerId', e.target.value)}
          placeholder={t('hints.noProvider')}
          options={(providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))}
        />
      </Field>
      {!form.providerId && (
        <Field label={t('fields.providerText')}>
          <Input value={form.providerText} onChange={(e) => set('providerText', e.target.value)} maxLength={200} />
        </Field>
      )}
      <Field label={t('fields.note')}>
        <Textarea rows={2} value={form.note} onChange={(e) => set('note', e.target.value)} />
      </Field>
      {mutation.error && <p className="field-error">{errorMessage(mutation.error, t)}</p>}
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
