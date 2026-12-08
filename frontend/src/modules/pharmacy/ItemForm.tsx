/**
 * "Packung erfassen" / "Packung bearbeiten" (right sidebar): every field of `PharmacyItemUpdate`. Edits send only
 * the changed fields - sending an unchanged `remaining` would reset the counting date (and the Reichweite).
 * The owner is always visible as `.badge.person` (or the household badge).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, DateInput, Field, Input, Select, Textarea, useToast } from '@/core/ui'
import {
  createItem,
  invalidateAfterChange,
  listLinkableMedications,
  listLocations,
  pharmacyKeys,
  updateItem,
  type ExpiryPrecision,
  type PharmacyItem,
  type PharmacyItemUpdate,
} from './api'
import {
  amountInput,
  fromApiExpiry,
  OwnerBadge,
  parseAmount,
  pharmacyError,
  toApiExpiry,
  useWriteAccess,
} from './shared'

interface FormState {
  owner: string // '' = household
  name: string
  pzn: string
  batch: string
  precision: ExpiryPrecision
  expiry: string
  quantity: string
  remaining: string
  unit: string
  strength: string
  form: string
  location: string
  openedAt: string
  useWithinDays: string
  medicationId: string
  notes: string
}

function fromItem(item: PharmacyItem): FormState {
  const precision: ExpiryPrecision = item.expiryPrecision ?? 'month'
  return {
    owner: item.personId ?? '',
    name: item.name,
    pzn: item.pzn ?? '',
    batch: item.batch ?? '',
    precision,
    expiry: fromApiExpiry(precision, item.expiry),
    quantity: amountInput(item.quantity),
    remaining: amountInput(item.remaining),
    unit: item.unit,
    strength: item.strength ?? '',
    form: item.form ?? '',
    location: item.location ?? '',
    openedAt: item.openedAt ?? '',
    useWithinDays: item.useWithinDays === null ? '' : String(item.useWithinDays),
    medicationId: item.medicationId ?? '',
    notes: item.notes ?? '',
  }
}

function emptyForm(owner: string): FormState {
  return {
    owner,
    name: '',
    pzn: '',
    batch: '',
    precision: 'month',
    expiry: '',
    quantity: '',
    remaining: '',
    unit: 'Stück',
    strength: '',
    form: '',
    location: '',
    openedAt: '',
    useWithinDays: '',
    medicationId: '',
    notes: '',
  }
}

/** Complete API values of the form (valid for create and, as a diff, for update). */
interface Values {
  personId: string | null
  name: string
  pzn: string | null
  batch: string | null
  expiry: string | null
  expiryPrecision: ExpiryPrecision | null
  quantity: number | null
  remaining: number | null
  unit: string
  strength: string | null
  form: string | null
  location: string | null
  openedAt: string | null
  useWithinDays: number | null
  medicationId: string | null
  notes: string | null
}

type InvalidField = 'name' | 'quantity' | 'remaining' | 'useWithinDays' | 'expiry'

/** Form state -> API values, or the key of the first invalid field. */
function toValues(state: FormState): { values: Values } | { invalid: InvalidField } {
  const name = state.name.trim()
  if (!name) return { invalid: 'name' }
  const quantity = parseAmount(state.quantity)
  if (quantity === undefined) return { invalid: 'quantity' }
  const remaining = parseAmount(state.remaining)
  if (remaining === undefined) return { invalid: 'remaining' }
  let useWithinDays: number | null = null
  if (state.useWithinDays.trim()) {
    const days = Number(state.useWithinDays)
    if (!Number.isInteger(days) || days < 1 || days > 3650) return { invalid: 'useWithinDays' }
    useWithinDays = days
  }
  const expiry = state.expiry.trim() ? toApiExpiry(state.precision, state.expiry) : null
  if (state.expiry.trim() && !expiry) return { invalid: 'expiry' }
  const text = (value: string) => value.trim() || null
  return {
    values: {
      personId: state.owner || null,
      name,
      pzn: text(state.pzn)?.replace(/\s+/g, '') ?? null,
      batch: text(state.batch),
      expiry,
      expiryPrecision: expiry ? state.precision : null,
      quantity,
      remaining,
      unit: state.unit.trim() || 'Stück',
      strength: text(state.strength),
      form: text(state.form),
      location: text(state.location),
      openedAt: state.openedAt || null,
      useWithinDays,
      medicationId: state.owner ? state.medicationId || null : null,
      notes: text(state.notes),
    },
  }
}

/** Only the changed keys (expiry and its precision travel together). */
function diff(before: Values, after: Values): PharmacyItemUpdate {
  const changed: Record<string, unknown> = {}
  for (const key of Object.keys(after) as Array<keyof Values>) {
    if (before[key] !== after[key]) changed[key] = after[key]
  }
  if ('expiry' in changed || 'expiryPrecision' in changed) {
    changed.expiry = after.expiry
    changed.expiryPrecision = after.expiryPrecision
  }
  return changed as PharmacyItemUpdate
}

export interface ItemFormProps {
  /** Edit mode when given */
  item?: PharmacyItem | null
  /** Owner preset for new packages (`null` = household) */
  defaultOwner?: string | null
  onDone: (item: PharmacyItem) => void
  onCancel: () => void
}

export function ItemForm({ item = null, defaultOwner = null, onDone, onCancel }: ItemFormProps) {
  const { t } = useTranslation('pharmacy')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { persons } = useActivePerson()
  const access = useWriteAccess()
  const datalistId = useId()
  const [state, setState] = useState<FormState>(() => (item ? fromItem(item) : emptyForm(defaultOwner ?? '')))
  const [invalid, setInvalid] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setState((current) => ({ ...current, [key]: value }))

  const locations = useQuery({ queryKey: pharmacyKeys.locations, queryFn: listLocations })
  const medications = useQuery({
    queryKey: pharmacyKeys.medications(state.owner),
    queryFn: () => listLinkableMedications(state.owner),
    enabled: state.owner !== '',
  })

  const ownerOptions = useMemo(() => {
    const options = access.household || item?.personId === null ? [{ value: '', label: t('owner.householdOption') }] : []
    for (const person of persons) {
      if (person.canWrite || person.id === item?.personId) options.push({ value: person.id, label: person.displayName })
    }
    return options
  }, [access.household, item?.personId, persons, t])

  const medicationOptions = useMemo(() => {
    const options = (medications.data ?? []).map((m) => ({
      value: m.medicationId,
      label: m.scheduleLabel ? `${m.name} · ${m.scheduleLabel}` : m.name,
    }))
    if (item?.medicationId && item.personId === state.owner && !options.some((o) => o.value === item.medicationId)) {
      options.push({ value: item.medicationId, label: item.medicationName ?? item.medicationId })
    }
    return options
  }, [medications.data, item, state.owner])

  const mutation = useMutation({
    mutationFn: async (values: Values) => {
      if (!item) return createItem({ ...values, source: 'manual' })
      const original = toValues(fromItem(item))
      const changes = 'values' in original ? diff(original.values, values) : values
      if (Object.keys(changes).length === 0) return null
      return updateItem(item.id, changes)
    },
    onSuccess: async (saved) => {
      if (!saved) {
        toast(t('form.noChanges'), { tone: 'info' })
        onDone(item!)
        return
      }
      await invalidateAfterChange(queryClient)
      toast(t('toast.saved'))
      onDone(saved)
    },
    onError: (error) => setProblem(pharmacyError(error, t)),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setProblem(null)
    const result = toValues(state)
    if ('invalid' in result) {
      setInvalid(result.invalid)
      return
    }
    setInvalid(null)
    mutation.mutate(result.values)
  }

  const changeOwner = (owner: string) => setState((current) => ({ ...current, owner, medicationId: '' }))
  const changePrecision = (precision: ExpiryPrecision) =>
    setState((current) => {
      const iso = toApiExpiry(current.precision, current.expiry)
      return { ...current, precision, expiry: iso ? fromApiExpiry(precision, iso) : '' }
    })
  const error = (key: string, text: string) => (invalid === key ? text : undefined)
  const title = item ? t('form.editTitle') : t('form.createTitle')

  return (
    <form className="pha-form stack" onSubmit={submit} aria-label={title} noValidate>
      <div className="pha-form-head">
        <h3>{title}</h3>
        <span className="muted small">{t('form.for')}</span>
        <OwnerBadge personId={state.owner || null} persons={persons} />
      </div>
      <Field label={t('fields.name')} error={error('name', t('form.nameRequired'))}>
        <Input value={state.name} onChange={(e) => set('name', e.target.value)} maxLength={300} required />
      </Field>
      <div className="field-row">
        <Field label={t('fields.strength')}>
          <Input value={state.strength} onChange={(e) => set('strength', e.target.value)} maxLength={120} />
        </Field>
        <Field label={t('fields.form')}>
          <Input value={state.form} onChange={(e) => set('form', e.target.value)} maxLength={120} />
        </Field>
      </div>
      <Field label={t('fields.owner')}>
        <Select value={state.owner} onChange={(e) => changeOwner(e.target.value)} options={ownerOptions} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.pzn')}>
          <Input value={state.pzn} onChange={(e) => set('pzn', e.target.value)} inputMode="numeric" maxLength={12} className="mono" />
        </Field>
        <Field label={t('fields.batch')}>
          <Input value={state.batch} onChange={(e) => set('batch', e.target.value)} maxLength={40} className="mono" />
        </Field>
      </div>
      <div className="field-row">
        <Field label={t('expiry.precision.label')}>
          <Select
            value={state.precision}
            onChange={(e) => changePrecision(e.target.value as ExpiryPrecision)}
            options={(['month', 'day'] as const).map((value) => ({ value, label: t(`expiry.precision.${value}`) }))}
          />
        </Field>
        {state.precision === 'month' ? (
          <Field label={t('fields.expiryMonth')} hint={t('form.monthHint')} error={error('expiry', t('form.expiryInvalid'))}>
            <Input type="month" value={state.expiry} onChange={(e) => set('expiry', e.target.value)} placeholder="2027-03" />
          </Field>
        ) : (
          <Field label={t('fields.expiryDay')} error={error('expiry', t('form.expiryInvalid'))}>
            <DateInput value={state.expiry} onValueChange={(value) => set('expiry', value ?? '')} />
          </Field>
        )}
      </div>
      <div className="field-row3">
        <Field label={t('fields.quantity')} error={error('quantity', t('form.numberInvalid'))}>
          <Input value={state.quantity} onChange={(e) => set('quantity', e.target.value)} inputMode="decimal" />
        </Field>
        <Field
          label={t('fields.remaining')}
          hint={item ? t('form.remainingHint') : undefined}
          error={error('remaining', t('form.numberInvalid'))}
        >
          <Input value={state.remaining} onChange={(e) => set('remaining', e.target.value)} inputMode="decimal" />
        </Field>
        <Field label={t('fields.unit')}>
          <Input value={state.unit} onChange={(e) => set('unit', e.target.value)} maxLength={40} />
        </Field>
      </div>
      <Field label={t('fields.location')} hint={t('form.locationHint')}>
        <Input value={state.location} onChange={(e) => set('location', e.target.value)} maxLength={120} list={datalistId} />
      </Field>
      <datalist id={datalistId}>
        {(locations.data ?? []).map((location) => (
          <option key={location} value={location} />
        ))}
      </datalist>
      <div className="field-row">
        <Field label={t('fields.openedAt')}>
          <DateInput value={state.openedAt} onValueChange={(value) => set('openedAt', value ?? '')} />
        </Field>
        <Field label={t('fields.useWithinDays')} error={error('useWithinDays', t('form.daysInvalid'))}>
          <Input
            type="number"
            min={1}
            max={3650}
            step={1}
            value={state.useWithinDays}
            onChange={(e) => set('useWithinDays', e.target.value)}
            inputMode="numeric"
          />
        </Field>
      </div>
      {state.owner !== '' && (
        <Field label={t('fields.medication')} hint={t('form.medicationHint')}>
          <Select
            value={state.medicationId}
            onChange={(e) => set('medicationId', e.target.value)}
            options={medicationOptions}
            placeholder={t('form.medicationNone')}
          />
        </Field>
      )}
      <Field label={t('fields.notes')}>
        <Textarea value={state.notes} onChange={(e) => set('notes', e.target.value)} rows={3} maxLength={10000} />
      </Field>
      {problem && (
        <p className="field-error" role="alert">
          {problem}
        </p>
      )}
      <div className="row pha-form-actions">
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
