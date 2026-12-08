/**
 * "Eintrag erfassen" / "Eintrag bearbeiten": catalog rule or free title, date with precision (day, month,
 * year - people often only know "05/2023"), provider, document, notes. The person is shown as `.badge.person`.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { Person } from '@/core/persons/PersonProvider'
import { formatDate, todayIso } from '@/core/format'
import { Button, DateInput, Field, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  checkupKeys,
  createEntry,
  listDocuments,
  listProviders,
  updateEntry,
  type CheckupEntry,
  type CheckupRule,
  type Precision,
} from './api'
import { checkupError, fromIso, localized, toDoneOn } from './shared'

const GROUP_ORDER = ['adult', 'cancer', 'dental', 'child']

export interface EntryFormProps {
  person: Person
  rules: CheckupRule[]
  /** Edit mode when given */
  entry?: CheckupEntry | null
  presetRuleId?: string | null
  onDone: (entry: CheckupEntry) => void
  onCancel: () => void
}

export function EntryForm({ person, rules, entry = null, presetRuleId = null, onDone, onCancel }: EntryFormProps) {
  const { t, i18n } = useTranslation('checkups')
  const lang = i18n.language
  const queryClient = useQueryClient()
  const toast = useToast()
  const [ruleId, setRuleId] = useState<string>(entry?.ruleId ?? presetRuleId ?? '')
  const [title, setTitle] = useState(entry?.title ?? '')
  const [precision, setPrecision] = useState<Precision>(entry?.precision ?? 'day')
  const [dateValue, setDateValue] = useState(entry ? fromIso(entry.precision, entry.doneOn) : todayIso())
  const [providerId, setProviderId] = useState(entry?.providerId ?? '')
  const [providerName, setProviderName] = useState(entry?.providerName ?? '')
  const [documentId, setDocumentId] = useState(entry?.documentId ?? '')
  const [notes, setNotes] = useState(entry?.notes ?? '')
  const [problem, setProblem] = useState<string | null>(null)

  const providers = useQuery({ queryKey: checkupKeys.providers, queryFn: listProviders })
  const documents = useQuery({ queryKey: checkupKeys.documents(person.id), queryFn: () => listDocuments(person.id) })

  const ruleOptions = useMemo(() => {
    const rank = (rule: CheckupRule) => {
      const index = GROUP_ORDER.indexOf(rule.group ?? '')
      return index === -1 ? GROUP_ORDER.length : index
    }
    return [...rules]
      .sort((a, b) => rank(a) - rank(b))
      .map((rule) => ({
        value: rule.id,
        label: rule.needsReview ? `${localized(rule.names, lang)} (${t('source.badge')})` : localized(rule.names, lang),
      }))
  }, [rules, lang, t])

  const mutation = useMutation({
    mutationFn: async () => {
      const doneOn = toDoneOn(precision, dateValue)
      if (!doneOn) throw new Error('date')
      const common = {
        ruleId: ruleId || null,
        title: title.trim() || null,
        doneOn,
        precision,
        providerId: providerId || null,
        providerName: providerName.trim() || null,
        documentId: documentId || null,
        notes: notes.trim() || null,
      }
      return entry ? updateEntry(entry.id, common) : createEntry({ personId: person.id, ...common })
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: checkupKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('form.saved'))
      onDone(saved)
    },
    onError: (error) => setProblem(error instanceof Error && error.message === 'date' ? t('form.dateInvalid') : checkupError(error, t)),
  })

  const changePrecision = (next: Precision) => {
    const iso = toDoneOn(precision, dateValue)
    setDateValue(iso ? fromIso(next, iso) : '')
    setPrecision(next)
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setProblem(null)
    if (!ruleId && !title.trim()) {
      setProblem(t('errors.title_required'))
      return
    }
    mutation.mutate()
  }

  return (
    <form className="chk-form stack" onSubmit={submit} aria-label={entry ? t('form.editTitle') : t('form.title')}>
      <div className="chk-form-head">
        <h3>{entry ? t('form.editTitle') : t('form.title')}</h3>
        <span className="muted small">{t('form.for')}</span> <PersonBadge name={person.displayName} color={person.color} />
      </div>
      <Field label={t('form.rule')}>
        <Select value={ruleId} onChange={(e) => setRuleId(e.target.value)} options={ruleOptions} placeholder={t('form.ruleOther')} />
      </Field>
      <Field label={t('form.titleLabel')} hint={ruleId ? t('form.titleOptional') : t('form.titleHint')}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required={!ruleId} />
      </Field>
      <div className="field-row">
        <Field label={t('precision.label')}>
          <Select
            value={precision}
            onChange={(e) => changePrecision(e.target.value as Precision)}
            options={(['day', 'month', 'year'] as const).map((value) => ({ value, label: t(`precision.${value}`) }))}
          />
        </Field>
        {precision === 'day' ? (
          <Field label={t('form.date')}>
            <DateInput value={dateValue} onValueChange={(value) => setDateValue(value ?? '')} max={todayIso()} required />
          </Field>
        ) : precision === 'month' ? (
          <Field label={t('form.month')} hint={t('form.monthHint')}>
            <Input type="month" value={dateValue} onChange={(e) => setDateValue(e.target.value)} placeholder="2023-05" required />
          </Field>
        ) : (
          <Field label={t('form.year')}>
            <Input type="number" inputMode="numeric" min={1900} max={9999} value={dateValue} onChange={(e) => setDateValue(e.target.value)} required />
          </Field>
        )}
      </div>
      <Field label={t('form.provider')}>
        <Select
          value={providerId}
          onChange={(e) => setProviderId(e.target.value)}
          placeholder={t('form.providerNone')}
          options={(providers.data?.items ?? []).map((p) => ({ value: p.id, label: p.name }))}
        />
      </Field>
      <Field label={t('form.providerName')}>
        <Input value={providerName} onChange={(e) => setProviderName(e.target.value)} maxLength={200} />
      </Field>
      <Field label={t('form.document')}>
        <Select
          value={documentId}
          onChange={(e) => setDocumentId(e.target.value)}
          placeholder={t('form.documentNone')}
          options={(documents.data?.items ?? []).map((d) => ({
            value: d.id,
            label: [d.title || d.originalFilename, d.documentDate ? formatDate(d.documentDate) : null].filter(Boolean).join(' · '),
          }))}
        />
      </Field>
      <Field label={t('form.notes')}>
        <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} />
      </Field>
      {problem && (
        <p className="field-error" role="alert">
          {problem}
        </p>
      )}
      <div className="row chk-form-actions">
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t('common:actions.cancel')}
        </Button>
      </div>
      <p className="muted tiny">{t('recordOnly')}</p>
    </form>
  )
}
