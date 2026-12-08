/**
 * Behandler: the person's care team. Providers are shared core rows (/api/v1/providers); the form picks an
 * existing one or creates it inline through the providers API, then stores the role for this person.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Badge, Button, Field, Input, KeyValue, PersonBadge, Select, Textarea, TextButton, useToast } from '@/core/ui'
import {
  CARE_ROLES,
  createCareMember,
  createProvider,
  formatPartial,
  invalidateProfile,
  invalidFields,
  listProviders,
  orNull,
  profileKeys,
  PROVIDER_KINDS,
  updateCareMember,
  type CareMember,
  type CareRole,
  type ProviderKind,
} from './api'
import { PhoneLink, WebsiteLink } from './parts'

export function CareList({
  items,
  selectedId,
  onSelect,
}: {
  items: CareMember[]
  selectedId: string | null
  onSelect: (member: CareMember) => void
}) {
  const { t } = useTranslation('profile')
  return (
    <ul className="prf-list">
      {items.map((member) => (
        <li key={member.id}>
          <button
            type="button"
            className="prf-item"
            aria-current={member.id === selectedId ? 'true' : undefined}
            onClick={() => onSelect(member)}
          >
            <span className="prf-item-main">
              <span className="prf-item-title">
                <strong>{member.provider.name}</strong>
                <Badge tone="neutral">{t(`role.${member.role}`)}</Badge>
              </span>
              {(member.provider.specialty || member.provider.phone) && (
                <span className="prf-item-meta">{[member.provider.specialty, member.provider.phone].filter(Boolean).join(' · ')}</span>
              )}
              {member.provider.address && <span className="prf-item-meta">{member.provider.address}</span>}
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function CareDetails({
  member,
  canWrite,
  onEdit,
  onDelete,
}: {
  member: CareMember
  canWrite: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const { t, i18n } = useTranslation('profile')
  const p = member.provider
  return (
    <div className="stack">
      <div className="row prf-form-head">
        <h3>{p.name}</h3>
        <Badge tone="neutral">{t(`role.${member.role}`)}</Badge>
      </div>
      <KeyValue
        items={[
          [t('fields.specialty'), p.specialty],
          [t('fields.phone'), p.phone ? <PhoneLink phone={p.phone} /> : null],
          [t('fields.email'), p.email],
          [t('fields.website'), p.website ? <WebsiteLink website={p.website} /> : null],
          [t('fields.address'), p.address ? <span className="prf-pre">{p.address}</span> : null],
          [t('fields.since'), member.since ? formatPartial(member.since, i18n.language) : null],
          [t('fields.note'), member.note],
        ]}
      />
      <p className="muted small">{t('care.providerHint')}</p>
      {canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          <Button variant="danger" icon="trash" onClick={onDelete}>
            {t('care.remove')}
          </Button>
        </div>
      )}
    </div>
  )
}

interface CareState {
  providerId: string
  role: CareRole
  since: string
  note: string
  newProvider: boolean
  providerName: string
  providerKind: ProviderKind
  providerSpecialty: string
  providerPhone: string
  providerAddress: string
}

export interface CareFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** `null` = create */
  member: CareMember | null
  /** Create form: preselected role (e.g. Hausarzt when none exists yet) */
  defaultRole?: CareRole
  onSaved: (member: CareMember) => void
  onCancel: () => void
}

export function CareForm({ personId, personName, personColor, member, defaultRole = 'hausarzt', onSaved, onCancel }: CareFormProps) {
  const { t } = useTranslation('profile')
  const queryClient = useQueryClient()
  const toast = useToast()
  const providers = useQuery({ queryKey: profileKeys.providers, queryFn: listProviders, staleTime: 60_000 })
  const [form, setForm] = useState<CareState>(() => ({
    providerId: member?.providerId ?? '',
    role: member?.role ?? defaultRole,
    since: member?.since ?? '',
    note: member?.note ?? '',
    newProvider: false,
    providerName: '',
    providerKind: 'praxis',
    providerSpecialty: '',
    providerPhone: '',
    providerAddress: '',
  }))
  const set = (patch: Partial<CareState>) => setForm((f) => ({ ...f, ...patch }))
  const [missingProvider, setMissingProvider] = useState(false)

  const mutation = useMutation({
    mutationFn: async () => {
      let providerId = form.providerId
      if (form.newProvider) {
        const created = await createProvider({
          name: form.providerName.trim(),
          kind: form.providerKind,
          specialty: orNull(form.providerSpecialty),
          phone: orNull(form.providerPhone),
          address: orNull(form.providerAddress),
        })
        providerId = created.id
        // keep the new provider selected if saving the care-team entry fails below
        setForm((f) => ({ ...f, newProvider: false, providerId: created.id }))
        await queryClient.invalidateQueries({ queryKey: profileKeys.providers })
        await queryClient.invalidateQueries({ queryKey: ['providers'] })
      }
      const body = { providerId, role: form.role, since: orNull(form.since), note: orNull(form.note) }
      return member ? updateCareMember(member.id, body) : createCareMember({ ...body, personId })
    },
    onSuccess: async (saved) => {
      await invalidateProfile(queryClient)
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  const invalid = invalidFields(mutation.error)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const hasProvider = form.newProvider ? form.providerName.trim() !== '' : form.providerId !== ''
    setMissingProvider(!hasProvider)
    if (hasProvider) mutation.mutate()
  }
  const title = t(member ? 'care.editTitle' : 'care.createTitle')

  return (
    <form className="prf-form stack" onSubmit={submit} aria-label={title}>
      <div className="row prf-form-head">
        <h3>{title}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.role')}>
        <Select
          value={form.role}
          options={CARE_ROLES.map((r) => ({ value: r, label: t(`role.${r}`) }))}
          onChange={(e) => set({ role: e.target.value as CareRole })}
        />
      </Field>
      {form.newProvider ? (
        <fieldset className="prf-fieldset">
          <legend>{t('care.newProvider')}</legend>
          <Field label={t('fields.providerName')} error={missingProvider ? t('care.providerRequired') : undefined}>
            <Input value={form.providerName} onChange={(e) => set({ providerName: e.target.value })} maxLength={200} />
          </Field>
          <div className="field-row">
            <Field label={t('fields.providerKind')}>
              <Select
                value={form.providerKind}
                options={PROVIDER_KINDS.map((k) => ({ value: k, label: t(`providerKind.${k}`) }))}
                onChange={(e) => set({ providerKind: e.target.value as ProviderKind })}
              />
            </Field>
            <Field label={t('fields.specialty')}>
              <Input value={form.providerSpecialty} onChange={(e) => set({ providerSpecialty: e.target.value })} maxLength={120} />
            </Field>
          </div>
          <Field label={t('fields.phone')}>
            <Input type="tel" value={form.providerPhone} onChange={(e) => set({ providerPhone: e.target.value })} maxLength={64} />
          </Field>
          <Field label={t('fields.address')}>
            <Textarea rows={2} value={form.providerAddress} onChange={(e) => set({ providerAddress: e.target.value })} />
          </Field>
          <TextButton onClick={() => set({ newProvider: false })}>{t('care.existingProvider')}</TextButton>
        </fieldset>
      ) : (
        <div className="stack">
          <Field label={t('fields.provider')} error={missingProvider ? t('care.providerRequired') : undefined}>
            <Select
              value={form.providerId}
              placeholder={t('care.chooseProvider')}
              options={(providers.data?.items ?? []).map((p) => ({
                value: p.id,
                label: p.specialty ? `${p.name} · ${p.specialty}` : p.name,
              }))}
              onChange={(e) => set({ providerId: e.target.value })}
            />
          </Field>
          <TextButton onClick={() => set({ newProvider: true, providerId: '' })}>+ {t('care.newProvider')}</TextButton>
        </div>
      )}
      <Field label={t('fields.since')} hint={t('fields.sinceHint')} error={invalid.has('since') ? t('form.invalid') : undefined}>
        <Input value={form.since} onChange={(e) => set({ since: e.target.value })} inputMode="numeric" />
      </Field>
      <Field label={t('fields.note')}>
        <Textarea rows={2} value={form.note} onChange={(e) => set({ note: e.target.value })} />
      </Field>
      <p className="muted small">{t('care.providerHint')}</p>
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
