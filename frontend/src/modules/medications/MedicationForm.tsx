/**
 * Create / edit a medication as prescribed. PZN lookup in the local cache (name entered once is remembered),
 * ATC autocomplete from the imported ATC-GM, prescriber from the providers list or as free text.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { todayIso } from '@/core/format'
import { Button, Checkbox, DateInput, Field, IconButton, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  atcStatus,
  createMedication,
  invalidateMedications,
  listProviders,
  lookupPzn,
  medicationKeys,
  savePzn,
  searchAtc,
  updateMedication,
  type Ingredient,
  type MedicationDetail,
  type MedicationStatus,
} from './api'
import { medicationError } from './parts'
import { emptySchedule, ScheduleEditor, toScheduleInput, type ScheduleValue } from './ScheduleEditor'

interface FormState {
  name: string
  ingredients: Ingredient[]
  strength: string
  form: string
  pzn: string
  atc: string
  reason: string
  prescriberId: string
  prescriberName: string
  startDate: string | null
  endDate: string | null
  status: MedicationStatus
  asNeeded: boolean
  instructions: string
  notes: string
}

function initial(medication: MedicationDetail | null): FormState {
  return {
    name: medication?.name ?? '',
    ingredients: medication?.ingredients.map((i) => ({ name: i.name, strength: i.strength })) ?? [],
    strength: medication?.strength ?? '',
    form: medication?.form ?? '',
    pzn: medication?.pzn ?? '',
    atc: medication?.atc ?? '',
    reason: medication?.reason ?? '',
    prescriberId: medication?.prescriberId ?? '',
    prescriberName: medication?.prescriberName ?? '',
    startDate: medication?.startDate ?? (medication ? null : todayIso()),
    endDate: medication?.endDate ?? null,
    status: medication?.status ?? 'active',
    asNeeded: medication?.asNeeded ?? false,
    instructions: medication?.instructions ?? '',
    notes: medication?.notes ?? '',
  }
}

const orNull = (value: string) => (value.trim() ? value.trim() : null)
const PZN_LIKE = /^\s*(?:PZN)?\s*-?\s*\d{7,8}\s*$/i

export function MedicationForm({
  personId,
  personName,
  personColor,
  medication,
  onDone,
  onCancel,
}: {
  personId: string
  personName: string
  personColor?: string | null
  medication: MedicationDetail | null
  onDone: (id: string) => void
  onCancel?: () => void
}) {
  const { t } = useTranslation('medications')
  const queryClient = useQueryClient()
  const toast = useToast()
  const atcList = useId()
  const [state, setState] = useState<FormState>(() => initial(medication))
  const [schedule, setSchedule] = useState<ScheduleValue>(() => emptySchedule(null))
  const [pznInfo, setPznInfo] = useState<{ known: boolean; name?: string } | null>(null)
  const set = (patch: Partial<FormState>) => setState((s) => ({ ...s, ...patch }))

  const providers = useQuery({ queryKey: medicationKeys.providers, queryFn: listProviders, staleTime: 60_000 })
  const atcAvailable = useQuery({ queryKey: medicationKeys.atcStatus, queryFn: atcStatus, staleTime: 300_000 })
  const atcQuery = state.atc.trim()
  const atc = useQuery({
    queryKey: medicationKeys.atc(atcQuery),
    queryFn: () => searchAtc(atcQuery),
    enabled: atcQuery.length >= 2 && (atcAvailable.data?.count ?? 0) > 0,
    staleTime: 60_000,
  })

  const checkPzn = async () => {
    if (!PZN_LIKE.test(state.pzn)) {
      setPznInfo(null)
      return
    }
    try {
      const entry = await lookupPzn(state.pzn.trim())
      if (!entry) {
        setPznInfo({ known: false })
        return
      }
      setPznInfo({ known: true, name: entry.name })
      setState((s) => ({
        ...s,
        name: s.name || entry.name,
        strength: s.strength || entry.strength || '',
        form: s.form || entry.form || '',
        atc: s.atc || entry.atc || '',
      }))
    } catch {
      setPznInfo(null)
    }
  }

  const mutation = useMutation({
    mutationFn: async () => {
      const fields = {
        name: state.name.trim(),
        ingredients: state.ingredients.filter((i) => i.name.trim()).map((i) => ({ name: i.name.trim(), strength: orNull(i.strength ?? '') })),
        strength: orNull(state.strength),
        form: orNull(state.form),
        pzn: orNull(state.pzn),
        atc: orNull(state.atc.split(' ')[0] ?? ''),
        reason: orNull(state.reason),
        prescriberId: state.prescriberId || null,
        prescriberName: orNull(state.prescriberName),
        startDate: state.startDate,
        endDate: state.endDate,
        status: state.status,
        asNeeded: state.asNeeded,
        instructions: orNull(state.instructions),
        notes: orNull(state.notes),
      }
      const saved = medication
        ? await updateMedication(medication.id, fields)
        : await createMedication({ personId, ...fields, schedule: toScheduleInput({ ...schedule, validFrom: schedule.validFrom ?? state.startDate }) })
      if (fields.pzn && saved.pzn && pznInfo && !pznInfo.known) {
        // the name is entered once and then known for later scans (plan.md §10)
        await savePzn(saved.pzn, { name: fields.name, strength: fields.strength, form: fields.form, ingredients: fields.ingredients }).catch(() => undefined)
      }
      return saved
    },
    onSuccess: async (saved) => {
      await invalidateMedications(queryClient)
      toast(t('form.saved'))
      onDone(saved.id)
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }

  const providerOptions = (providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))

  return (
    <form className="med-form stack" onSubmit={submit} aria-label={medication ? t('form.editTitle') : t('form.newTitle')}>
      <div className="row med-form-head">
        <h3>{medication ? t('form.editTitle') : t('form.newTitle')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.name')}>
        <Input value={state.name} required maxLength={300} onChange={(e) => set({ name: e.target.value })} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.strength')}>
          <Input value={state.strength} maxLength={120} onChange={(e) => set({ strength: e.target.value })} />
        </Field>
        <Field label={t('fields.form')}>
          <Input value={state.form} maxLength={120} onChange={(e) => set({ form: e.target.value })} />
        </Field>
      </div>
      <fieldset className="med-ingredients">
        <legend>{t('fields.ingredients')}</legend>
        {state.ingredients.map((ingredient, index) => (
          <div key={index} className="row med-ingredient">
            <Input
              aria-label={t('fields.ingredient')}
              value={ingredient.name}
              onChange={(e) => {
                const next = state.ingredients.slice()
                next[index] = { ...ingredient, name: e.target.value }
                set({ ingredients: next })
              }}
            />
            <Input
              aria-label={t('fields.strength')}
              value={ingredient.strength ?? ''}
              className="med-ingredient-strength"
              onChange={(e) => {
                const next = state.ingredients.slice()
                next[index] = { ...ingredient, strength: e.target.value }
                set({ ingredients: next })
              }}
            />
            <IconButton
              icon="x"
              label={t('form.removeIngredient')}
              onClick={() => set({ ingredients: state.ingredients.filter((_, i) => i !== index) })}
            />
          </div>
        ))}
        <Button size="small" icon="plus" onClick={() => set({ ingredients: [...state.ingredients, { name: '', strength: null }] })}>
          {t('form.addIngredient')}
        </Button>
      </fieldset>
      <div className="field-row">
        <Field
          label={t('fields.pzn')}
          hint={pznInfo ? (pznInfo.known ? t('form.pznKnown', { name: pznInfo.name }) : t('form.pznUnknown')) : undefined}
        >
          <Input value={state.pzn} inputMode="numeric" maxLength={14} onChange={(e) => set({ pzn: e.target.value })} onBlur={() => void checkPzn()} />
        </Field>
        <Field
          label={t('fields.atc')}
          hint={(atcAvailable.data?.count ?? 0) > 0 ? t('form.atcHint') : t('form.atcMissing')}
        >
          <Input value={state.atc} list={atcList} maxLength={60} onChange={(e) => set({ atc: e.target.value })} />
        </Field>
        <datalist id={atcList}>
          {(atc.data ?? []).map((entry) => (
            <option key={entry.code} value={entry.code}>
              {entry.name}
            </option>
          ))}
        </datalist>
      </div>
      <Field label={t('fields.reason')}>
        <Input value={state.reason} maxLength={2000} onChange={(e) => set({ reason: e.target.value })} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.prescriber')}>
          <Select value={state.prescriberId} options={providerOptions} placeholder="–" onChange={(e) => set({ prescriberId: e.target.value })} />
        </Field>
        <Field label={t('fields.prescriberFree')}>
          <Input value={state.prescriberName} maxLength={200} onChange={(e) => set({ prescriberName: e.target.value })} />
        </Field>
      </div>
      <div className="field-row">
        <Field label={t('fields.start')}>
          <DateInput value={state.startDate} onValueChange={(startDate) => set({ startDate })} />
        </Field>
        <Field label={t('fields.end')}>
          <DateInput value={state.endDate} onValueChange={(endDate) => set({ endDate })} />
        </Field>
      </div>
      <div className="field-row">
        <Field label={t('fields.status')}>
          <Select
            value={state.status}
            onChange={(e) => set({ status: e.target.value as MedicationStatus })}
            options={(['active', 'paused', 'stopped'] as const).map((s) => ({ value: s, label: t(`status.${s}`) }))}
          />
        </Field>
        <Checkbox label={t('fields.asNeeded')} checked={state.asNeeded} onChange={(e) => set({ asNeeded: e.target.checked })} />
      </div>
      {!medication && <ScheduleEditor value={schedule} onChange={setSchedule} showValidFrom={false} />}
      <Field label={t('fields.instructions')}>
        <Textarea value={state.instructions} rows={2} maxLength={2000} onChange={(e) => set({ instructions: e.target.value })} />
      </Field>
      <Field label={t('fields.notes')}>
        <Textarea value={state.notes} rows={2} maxLength={10000} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
      {mutation.error && (
        <p className="field-error" role="alert">
          {medicationError(mutation.error, t)}
        </p>
      )}
      <div className="row">
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('common:actions.save')}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel}>
            {t('common:actions.cancel')}
          </Button>
        )}
      </div>
    </form>
  )
}
