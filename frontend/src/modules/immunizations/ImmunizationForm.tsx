/**
 * Create / edit a vaccination as written in the Impfbuch (right sidebar, Details tab). The trade name is
 * free text; a name known to the catalog preselects its target diseases, which stay editable.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Button, Checkbox, DateInput, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  createImmunization,
  getCatalog,
  immunizationKeys,
  invalidFields,
  listDocuments,
  listProviders,
  localName,
  matchProduct,
  updateImmunization,
  type Immunization,
} from './api'

export interface ImmunizationFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** Existing entry = edit mode */
  initial?: Immunization | null
  onSaved: (entry: Immunization) => void
  onCancel: () => void
}

const blank = (value: string) => (value.trim() ? value.trim() : null)

export function ImmunizationForm({ personId, personName, personColor, initial, onSaved, onCancel }: ImmunizationFormProps) {
  const { t, i18n } = useTranslation('immunizations')
  const queryClient = useQueryClient()
  const toast = useToast()
  const listId = useId()
  const [administeredOn, setAdministeredOn] = useState<string | null>(initial?.administeredOn ?? null)
  const [vaccineName, setVaccineName] = useState(initial?.vaccineName ?? '')
  const [targets, setTargets] = useState<string[]>(initial?.targets ?? [])
  const [targetsTouched, setTargetsTouched] = useState(Boolean(initial))
  const [batch, setBatch] = useState(initial?.batch ?? '')
  const [doseNumber, setDoseNumber] = useState(initial?.doseNumber ? String(initial.doseNumber) : '')
  const [providerId, setProviderId] = useState(initial?.providerId ?? '')
  const [providerText, setProviderText] = useState(initial?.providerText ?? '')
  const [note, setNote] = useState(initial?.note ?? '')
  const [sourceDocumentId, setSourceDocumentId] = useState('')

  const catalog = useQuery({ queryKey: immunizationKeys.catalog, queryFn: getCatalog, staleTime: 600_000 })
  const providers = useQuery({ queryKey: immunizationKeys.providers, queryFn: listProviders, staleTime: 300_000 })
  const documents = useQuery({
    queryKey: immunizationKeys.documents(personId),
    queryFn: () => listDocuments(personId),
    enabled: !initial,
  })
  const product = matchProduct(catalog.data, vaccineName)

  const changeName = (value: string) => {
    setVaccineName(value)
    const matched = matchProduct(catalog.data, value)
    if (matched && (!targetsTouched || targets.length === 0)) setTargets([...matched.targets])
  }
  const toggleTarget = (id: string, on: boolean) => {
    setTargetsTouched(true)
    setTargets((list) => (on ? [...list, id] : list.filter((x) => x !== id)))
  }

  const mutation = useMutation({
    mutationFn: () => {
      const dose = doseNumber.trim() ? Number(doseNumber) : null
      const fields = {
        administeredOn: administeredOn ?? '',
        vaccineName: vaccineName.trim(),
        targets,
        batch: blank(batch),
        doseNumber: dose !== null && Number.isFinite(dose) ? dose : null,
        providerId: providerId || null,
        providerText: providerId ? null : blank(providerText),
        note: blank(note),
      }
      if (initial) return updateImmunization(initial.id, { ...fields, productId: product?.id ?? null })
      return createImmunization({
        personId,
        ...fields,
        ...(product ? { productId: product.id } : {}),
        sourceDocumentId: sourceDocumentId || null,
      })
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: immunizationKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t(initial ? 'toast.saved' : 'toast.created'))
      onSaved(saved)
    },
  })
  const invalid = mutation.error ? invalidFields(mutation.error) : new Set<string>()
  const fieldError = (name: string) => (invalid.has(name) ? t('form.invalid') : undefined)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!vaccineName.trim() || !administeredOn) return
    mutation.mutate()
  }

  const productNames = Array.from(
    new Set((catalog.data?.products ?? []).flatMap((p) => [...p.aliases, localName(p.names, i18n.language)])),
  ).sort((a, b) => a.localeCompare(b))
  const providerOptions = (providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))
  const documentOptions = (documents.data?.items ?? []).map((d) => ({ value: d.id, label: d.title || d.originalFilename }))
  const catalogTargets = catalog.data?.targets ?? []

  return (
    <form className="imm-form" onSubmit={submit} aria-label={t(initial ? 'form.editTitle' : 'form.createTitle')}>
      <div className="imm-form-head">
        <h3>{t(initial ? 'form.editTitle' : 'form.createTitle')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.administeredOn')} error={fieldError('administeredOn')}>
        <DateInput value={administeredOn} onValueChange={setAdministeredOn} required />
      </Field>
      <Field
        label={t('fields.vaccineName')}
        hint={product ? t('form.matched', { name: localName(product.names, i18n.language) }) : t('hints.vaccineName')}
        error={fieldError('vaccineName')}
      >
        <Input value={vaccineName} onChange={(e) => changeName(e.target.value)} list={listId} required maxLength={200} autoComplete="off" />
      </Field>
      <datalist id={listId}>
        {productNames.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      {catalogTargets.length > 0 ? (
        <fieldset className="imm-targets">
          <legend>{t('fields.targets')}</legend>
          <p className="field-hint">{t('hints.targets')}</p>
          <div className="imm-target-grid">
            {catalogTargets.map((target) => (
              <Checkbox
                key={target.id}
                label={localName(target.names, i18n.language)}
                checked={targets.includes(target.id)}
                onChange={(e) => toggleTarget(target.id, e.target.checked)}
              />
            ))}
          </div>
          {fieldError('targets') && <span className="field-error">{fieldError('targets')}</span>}
        </fieldset>
      ) : (
        <p className="muted small">{t('hints.noCatalog')}</p>
      )}
      <div className="field-row">
        <Field label={t('fields.batch')} hint={t('hints.batch')} error={fieldError('batch')}>
          <Input value={batch} onChange={(e) => setBatch(e.target.value)} maxLength={80} className="mono" />
        </Field>
        <Field label={t('fields.doseNumber')} error={fieldError('doseNumber')}>
          <Input type="number" min={1} max={20} value={doseNumber} onChange={(e) => setDoseNumber(e.target.value)} />
        </Field>
      </div>
      <Field label={t('fields.provider')}>
        <Select value={providerId} onChange={(e) => setProviderId(e.target.value)} options={providerOptions} placeholder={t('form.noProvider')} />
      </Field>
      {!providerId && (
        <Field label={t('fields.providerText')} hint={t('hints.providerText')} error={fieldError('providerText')}>
          <Input value={providerText} onChange={(e) => setProviderText(e.target.value)} maxLength={200} />
        </Field>
      )}
      {!initial && documentOptions.length > 0 && (
        <Field label={t('fields.sourceDocument')}>
          <Select value={sourceDocumentId} onChange={(e) => setSourceDocumentId(e.target.value)} options={documentOptions} placeholder={t('form.noDocument')} />
        </Field>
      )}
      <Field label={t('fields.note')}>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
      </Field>
      {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error, t)}</p>}
      <div className="row imm-form-actions">
        <Button type="submit" variant="primary" busy={mutation.isPending} disabled={!vaccineName.trim() || !administeredOn}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t('common:actions.cancel')}
        </Button>
      </div>
    </form>
  )
}
