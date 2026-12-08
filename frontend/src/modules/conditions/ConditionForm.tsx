/**
 * Create / edit a diagnosis "as recorded" (right sidebar, Details tab). Partial dates are plain text; the
 * backend normalises "03.2019" -> "2019-03" and rejects impossible dates (shown at the field).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Button, DateInput, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  conditionKeys,
  createCondition,
  icdStatus,
  invalidFields,
  listDocuments,
  listProviders,
  STATUSES,
  updateCondition,
  type Condition,
  type ConditionStatus,
} from './api'
import { IcdAutocomplete } from './IcdAutocomplete'

export interface ConditionFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** Existing condition = edit mode */
  initial?: Condition | null
  onSaved: (condition: Condition) => void
  onCancel: () => void
}

const blank = (value: string) => (value.trim() ? value.trim() : null)

export function ConditionForm({ personId, personName, personColor, initial, onSaved, onCancel }: ConditionFormProps) {
  const { t } = useTranslation('conditions')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [displayText, setDisplayText] = useState(initial?.displayText ?? '')
  const [code, setCode] = useState(initial?.icd10Code ?? '')
  const [status, setStatus] = useState<ConditionStatus>(initial?.status ?? 'active')
  const [onset, setOnset] = useState(initial?.onset ?? '')
  const [resolved, setResolved] = useState(initial?.resolved ?? '')
  const [recordedOn, setRecordedOn] = useState<string | null>(initial?.recordedOn ?? null)
  const [providerId, setProviderId] = useState(initial?.providerId ?? '')
  const [providerText, setProviderText] = useState(initial?.providerText ?? '')
  const [note, setNote] = useState(initial?.note ?? '')
  const [sourceDocumentId, setSourceDocumentId] = useState('')

  const providers = useQuery({ queryKey: conditionKeys.providers, queryFn: listProviders, staleTime: 300_000 })
  const icd = useQuery({ queryKey: conditionKeys.icdStatus, queryFn: icdStatus, staleTime: 300_000 })
  const documents = useQuery({
    queryKey: conditionKeys.documents(personId),
    queryFn: () => listDocuments(personId),
    enabled: !initial,
  })

  const mutation = useMutation({
    mutationFn: () => {
      const fields = {
        displayText: displayText.trim(),
        icd10Code: blank(code),
        status,
        onset: blank(onset),
        resolved: blank(resolved),
        recordedOn: recordedOn || null,
        providerId: providerId || null,
        providerText: blank(providerText),
        note: blank(note),
      }
      return initial
        ? updateCondition(initial.id, fields)
        : createCondition({ ...fields, personId, sourceDocumentId: sourceDocumentId || null })
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: conditionKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t(initial ? 'toast.saved' : 'toast.created'))
      onSaved(saved)
    },
  })
  const invalid = mutation.error ? invalidFields(mutation.error) : new Set<string>()
  const fieldError = (name: string) => (invalid.has(name) ? t('form.invalid') : undefined)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!displayText.trim()) return
    mutation.mutate()
  }

  const providerOptions = (providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))
  const documentOptions = (documents.data?.items ?? []).map((d) => ({ value: d.id, label: d.title || d.originalFilename }))

  return (
    <form className="cond-form" onSubmit={submit} aria-label={t(initial ? 'form.editTitle' : 'form.createTitle')}>
      <div className="cond-form-head">
        <h3>{t(initial ? 'form.editTitle' : 'form.createTitle')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.icd10Code')} hint={icd.data && icd.data.count === 0 ? t('hints.icdMissing') : t('hints.code')} error={fieldError('icd10Code')}>
        <IcdAutocomplete
          value={code}
          onChange={setCode}
          onPick={(picked) => {
            if (!displayText.trim()) setDisplayText(picked.title)
          }}
          placeholder="J45.0 G"
        />
      </Field>
      <Field label={t('fields.displayText')} hint={t('hints.displayText')} error={fieldError('displayText')}>
        <Input value={displayText} onChange={(e) => setDisplayText(e.target.value)} required maxLength={300} />
      </Field>
      <Field label={t('fields.status')}>
        <Select
          value={status}
          onChange={(e) => setStatus(e.target.value as ConditionStatus)}
          options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))}
        />
      </Field>
      <div className="field-row">
        <Field label={t('fields.onset')} hint={t('hints.partialDate')} error={fieldError('onset')}>
          <Input value={onset} onChange={(e) => setOnset(e.target.value)} inputMode="numeric" placeholder="2019-03" />
        </Field>
        <Field label={t('fields.resolved')} hint={t('hints.partialDate')} error={fieldError('resolved')}>
          <Input value={resolved} onChange={(e) => setResolved(e.target.value)} inputMode="numeric" />
        </Field>
      </div>
      <Field label={t('fields.recordedOn')} hint={t('hints.recordedOn')} error={fieldError('recordedOn')}>
        <DateInput value={recordedOn} onValueChange={setRecordedOn} />
      </Field>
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
      <div className="row cond-form-actions">
        <Button type="submit" variant="primary" busy={mutation.isPending} disabled={!displayText.trim()}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t('common:actions.cancel')}
        </Button>
      </div>
    </form>
  )
}
