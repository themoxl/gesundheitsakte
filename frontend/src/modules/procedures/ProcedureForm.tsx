/** Create / edit form of an examination (right sidebar "Details" tab). The assessment is copied verbatim. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { todayIso } from '@/core/format'
import { Button, DateInput, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  createProcedure,
  invalidFields,
  KINDS,
  listProviders,
  procedureKeys,
  updateProcedure,
  type Procedure,
  type ProcedureKind,
} from './api'

interface FormState {
  kind: ProcedureKind
  title: string
  bodyRegion: string
  performedOn: string | null
  providerId: string
  providerText: string
  indication: string
  findingsSummary: string
  note: string
}

function initialState(procedure: Procedure | null): FormState {
  return {
    kind: procedure?.kind ?? 'mri',
    title: procedure?.title ?? '',
    bodyRegion: procedure?.bodyRegion ?? '',
    performedOn: procedure?.performedOn ?? todayIso(),
    providerId: procedure?.providerId ?? '',
    providerText: procedure?.providerText ?? '',
    indication: procedure?.indication ?? '',
    findingsSummary: procedure?.findingsSummary ?? '',
    note: procedure?.note ?? '',
  }
}

const orNull = (value: string) => (value.trim() ? value.trim() : null)

export interface ProcedureFormProps {
  personId: string
  personName: string
  personColor?: string | null
  procedure: Procedure | null
  onSaved: (procedure: Procedure) => void
  onCancel: () => void
}

export function ProcedureForm({ personId, personName, personColor, procedure, onSaved, onCancel }: ProcedureFormProps) {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState<FormState>(() => initialState(procedure))
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((f) => ({ ...f, [key]: value }))
  const providers = useQuery({ queryKey: procedureKeys.providers, queryFn: listProviders, staleTime: 300_000 })

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        kind: form.kind,
        title: form.title.trim(),
        bodyRegion: orNull(form.bodyRegion),
        performedOn: form.performedOn ?? todayIso(),
        providerId: form.providerId || null,
        providerText: orNull(form.providerText),
        indication: orNull(form.indication),
        // verbatim: keep inner line breaks, only trim the ends
        findingsSummary: form.findingsSummary.trim() ? form.findingsSummary.trim() : null,
        note: orNull(form.note),
      }
      return procedure ? updateProcedure(procedure.id, body) : createProcedure({ ...body, personId })
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: procedureKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  const invalid = invalidFields(mutation.error)
  const fieldError = (name: string) => (invalid.has(name) ? t('form.invalid') : undefined)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!form.title.trim() || !form.performedOn) return
    mutation.mutate()
  }

  return (
    <form className="proc-form stack" onSubmit={submit} aria-label={t(procedure ? 'form.editTitle' : 'form.createTitle')}>
      <div className="row proc-form-head">
        <h3>{t(procedure ? 'form.editTitle' : 'form.createTitle')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <div className="field-row">
        <Field label={t('fields.kind')} hint={t(`kindHint.${form.kind}`, { defaultValue: '' }) || undefined}>
          <Select
            value={form.kind}
            onChange={(e) => set('kind', e.target.value as ProcedureKind)}
            options={KINDS.map((k) => ({ value: k, label: t(`kind.${k}`) }))}
          />
        </Field>
        <Field label={t('fields.performedOn')} error={fieldError('performedOn')}>
          <DateInput value={form.performedOn} onValueChange={(v) => set('performedOn', v)} required />
        </Field>
      </div>
      <Field label={t('fields.title')} error={fieldError('title')}>
        <Input value={form.title} onChange={(e) => set('title', e.target.value)} required maxLength={300} />
      </Field>
      <Field label={t('fields.bodyRegion')}>
        <Input value={form.bodyRegion} onChange={(e) => set('bodyRegion', e.target.value)} maxLength={200} />
      </Field>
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
      <Field label={t('fields.indication')}>
        <Textarea rows={2} value={form.indication} onChange={(e) => set('indication', e.target.value)} />
      </Field>
      <Field label={t('fields.findingsSummary')} hint={t('hints.findingsSummary')}>
        <Textarea rows={6} value={form.findingsSummary} onChange={(e) => set('findingsSummary', e.target.value)} />
      </Field>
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
