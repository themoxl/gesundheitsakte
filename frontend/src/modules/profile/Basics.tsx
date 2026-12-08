/**
 * Stammdaten: read from the active person (PersonRead), edited through the existing persons API (PATCH
 * /api/v1/persons/{id}) - nothing is duplicated. Emergency contacts are only shown; they are edited in the
 * Notfallübersicht.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage, type Schemas } from '@/core/api'
import { formatDate } from '@/core/format'
import { Button, DateInput, Field, Input, KeyValue, PersonBadge, Select, useToast } from '@/core/ui'
import { invalidateProfile, updatePerson } from './api'
import { PhoneLink } from './parts'

type Person = Schemas['PersonRead']
type Sex = NonNullable<Person['sexForReference']>
const SEXES: Sex[] = ['female', 'male', 'unspecified']

export function BasicsCard({ person }: { person: Person }) {
  const { t } = useTranslation('profile')
  const contacts = person.emergencyContacts ?? []
  return (
    <div className="stack">
      <KeyValue
        items={[
          [t('fields.displayName'), person.displayName],
          [t('fields.birthDate'), person.birthDate ? formatDate(person.birthDate) : null],
          [t('fields.sexForReference'), person.sexForReference ? t(`sex.${person.sexForReference}`) : null],
          [t('fields.bloodGroup'), person.bloodGroup],
        ]}
      />
      <div className="prf-subhead">
        <h4>{t('basics.contacts')}</h4>
        <Link to="/emergency" className="small">
          {t('basics.editContacts')}
        </Link>
      </div>
      {contacts.length === 0 ? (
        <p className="muted small">{t('basics.noContacts')}</p>
      ) : (
        <ul className="prf-contacts">
          {contacts.map((contact, index) => (
            <li key={`${contact.name}-${index}`}>
              <strong>{contact.name}</strong>
              {contact.relation && <span className="muted"> · {contact.relation}</span>}
              {contact.phone && (
                <>
                  {' · '}
                  <PhoneLink phone={contact.phone} />
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

interface BasicsState {
  displayName: string
  birthDate: string | null
  sexForReference: Sex | ''
  bloodGroup: string
}

export function BasicsForm({ person, onDone }: { person: Person; onDone: () => void }) {
  const { t } = useTranslation('profile')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState<BasicsState>(() => ({
    displayName: person.displayName,
    birthDate: person.birthDate ?? null,
    sexForReference: person.sexForReference ?? '',
    bloodGroup: person.bloodGroup ?? '',
  }))
  const set = (patch: Partial<BasicsState>) => setForm((f) => ({ ...f, ...patch }))
  const save = useMutation({
    mutationFn: () =>
      updatePerson(person.id, {
        displayName: form.displayName.trim(),
        birthDate: form.birthDate,
        sexForReference: form.sexForReference || null,
        bloodGroup: form.bloodGroup.trim() || null,
      }),
    onSuccess: async () => {
      await invalidateProfile(queryClient, true)
      toast(t('common:state.saved'))
      onDone()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (form.displayName.trim()) save.mutate()
  }
  return (
    <form className="prf-form stack" onSubmit={submit} aria-label={t('basics.formTitle')}>
      <div className="row prf-form-head">
        <h3>{t('basics.formTitle')}</h3>
        <PersonBadge name={person.displayName} color={person.color} />
      </div>
      <p className="muted small">{t('basics.hint')}</p>
      <Field label={t('fields.displayName')}>
        <Input value={form.displayName} onChange={(e) => set({ displayName: e.target.value })} required maxLength={120} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.birthDate')}>
          <DateInput value={form.birthDate} onValueChange={(birthDate) => set({ birthDate })} />
        </Field>
        <Field label={t('fields.bloodGroup')} hint={t('fields.bloodGroupHint')}>
          <Input value={form.bloodGroup} onChange={(e) => set({ bloodGroup: e.target.value })} maxLength={16} />
        </Field>
      </div>
      <Field label={t('fields.sexForReference')} hint={t('fields.sexHint')}>
        <Select
          value={form.sexForReference}
          placeholder={t('fields.notSet')}
          options={SEXES.map((s) => ({ value: s, label: t(`sex.${s}`) }))}
          onChange={(e) => set({ sexForReference: e.target.value as Sex | '' })}
        />
      </Field>
      {save.error && <p className="field-error">{errorMessage(save.error, t, 'profile')}</p>}
      <div className="row">
        <Button type="submit" variant="primary" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          {t('common:actions.cancel')}
        </Button>
      </div>
    </form>
  )
}
