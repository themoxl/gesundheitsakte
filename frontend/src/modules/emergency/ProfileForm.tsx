/**
 * Edit form for the emergency data of one person (right sidebar "Details").
 * Blood group and emergency contacts are saved into the person row by the backend (one place for both pages).
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Button, Checkbox, Field, IconButton, Input, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import {
  emergencyKeys,
  ORGAN_DONATION,
  putProfile,
  type EmergencyContact,
  type EmergencyProfile,
  type EmergencyProfileUpdate,
  type Implant,
  type OrganDonation,
} from './api'

interface ContactRow {
  name: string
  relation: string
  phone: string
  note: string
}

interface ImplantRow {
  name: string
  bodySite: string
  implantedOn: string
  passport: boolean
  mriInfo: string
  note: string
}

interface FormState {
  bloodGroup: string
  bloodGroupSource: string
  contacts: ContactRow[]
  organDonation: OrganDonation | ''
  organDonationDetail: string
  organDonationLocation: string
  implants: ImplantRow[]
  directives: string
  notes: string
}

const emptyContact = (): ContactRow => ({ name: '', relation: '', phone: '', note: '' })
const emptyImplant = (): ImplantRow => ({ name: '', bodySite: '', implantedOn: '', passport: false, mriInfo: '', note: '' })

function fromProfile(profile: EmergencyProfile | undefined): FormState {
  return {
    bloodGroup: profile?.bloodGroup ?? '',
    bloodGroupSource: profile?.bloodGroupSource ?? '',
    contacts: (profile?.emergencyContacts ?? []).map((c) => ({
      name: c.name,
      relation: c.relation ?? '',
      phone: c.phone ?? '',
      note: c.note ?? '',
    })),
    organDonation: profile?.organDonation ?? '',
    organDonationDetail: profile?.organDonationDetail ?? '',
    organDonationLocation: profile?.organDonationLocation ?? '',
    implants: (profile?.implants ?? []).map((i) => ({
      name: i.name,
      bodySite: i.bodySite ?? '',
      implantedOn: i.implantedOn ?? '',
      passport: i.passport ?? false,
      mriInfo: i.mriInfo ?? '',
      note: i.note ?? '',
    })),
    directives: profile?.directives ?? '',
    notes: profile?.notes ?? '',
  }
}

const orNull = (value: string): string | null => (value.trim() ? value.trim() : null)

export function toUpdate(state: FormState): EmergencyProfileUpdate {
  const contacts: EmergencyContact[] = state.contacts
    .filter((c) => c.name.trim())
    .map((c) => ({ name: c.name.trim(), relation: c.relation.trim(), phone: c.phone.trim(), note: c.note.trim() }))
  const implants: Implant[] = state.implants
    .filter((i) => i.name.trim())
    .map((i) => ({
      name: i.name.trim(),
      bodySite: orNull(i.bodySite),
      implantedOn: orNull(i.implantedOn),
      passport: i.passport,
      mriInfo: orNull(i.mriInfo),
      note: orNull(i.note),
    }))
  return {
    bloodGroup: orNull(state.bloodGroup),
    bloodGroupSource: orNull(state.bloodGroupSource),
    emergencyContacts: contacts,
    organDonation: state.organDonation || null,
    organDonationDetail: orNull(state.organDonationDetail),
    organDonationLocation: orNull(state.organDonationLocation),
    implants,
    directives: orNull(state.directives),
    notes: orNull(state.notes),
  }
}

export interface ProfileFormProps {
  personId: string
  personName: string
  personColor?: string | null
  profile: EmergencyProfile | undefined
  canWrite: boolean
}

export function ProfileForm({ personId, personName, personColor, profile, canWrite }: ProfileFormProps) {
  const { t } = useTranslation('emergency')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [state, setState] = useState<FormState>(() => fromProfile(profile))

  // reload the form when another person is selected or fresh data arrived
  useEffect(() => setState(fromProfile(profile)), [profile])

  const mutation = useMutation({
    mutationFn: () => putProfile(personId, toUpdate(state)),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: emergencyKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['thea'] }),
        queryClient.invalidateQueries({ queryKey: ['summary'] }),
        queryClient.invalidateQueries({ queryKey: ['persons'] }),
      ])
      toast(t('common:state.saved'))
    },
  })

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setState((s) => ({ ...s, [key]: value }))
  const setContact = (index: number, patch: Partial<ContactRow>) =>
    set('contacts', state.contacts.map((c, i) => (i === index ? { ...c, ...patch } : c)))
  const setImplant = (index: number, patch: Partial<ImplantRow>) =>
    set('implants', state.implants.map((c, i) => (i === index ? { ...c, ...patch } : c)))

  const submit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }

  return (
    <form className="emg-form stack" onSubmit={submit} aria-label={t('form.title')}>
      <div className="emg-form-head">
        <h3>{t('form.title')}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      {!canWrite && <p className="muted small">{t('form.readOnly')}</p>}
      <fieldset className="emg-fieldset" disabled={!canWrite || mutation.isPending}>
        <legend>{t('form.bloodGroup')}</legend>
        <div className="field-row">
          <Field label={t('fields.bloodGroup')} hint={t('fields.bloodGroupHint')}>
            <Input value={state.bloodGroup} maxLength={16} onChange={(e) => set('bloodGroup', e.target.value)} />
          </Field>
          <Field label={t('fields.bloodGroupSource')} hint={t('fields.bloodGroupSourceHint')}>
            <Input value={state.bloodGroupSource} maxLength={200} onChange={(e) => set('bloodGroupSource', e.target.value)} />
          </Field>
        </div>
      </fieldset>

      <fieldset className="emg-fieldset" disabled={!canWrite || mutation.isPending}>
        <legend>{t('form.contacts')}</legend>
        {state.contacts.length === 0 && <p className="muted small">{t('form.noContacts')}</p>}
        {state.contacts.map((contact, index) => (
          <div key={index} className="emg-row card">
            <div className="field-row">
              <Field label={t('fields.contactName')}>
                <Input value={contact.name} maxLength={120} onChange={(e) => setContact(index, { name: e.target.value })} />
              </Field>
              <Field label={t('fields.contactRelation')}>
                <Input value={contact.relation} onChange={(e) => setContact(index, { relation: e.target.value })} />
              </Field>
            </div>
            <div className="field-row">
              <Field label={t('fields.contactPhone')}>
                <Input type="tel" value={contact.phone} onChange={(e) => setContact(index, { phone: e.target.value })} />
              </Field>
              <Field label={t('fields.contactNote')}>
                <Input value={contact.note} onChange={(e) => setContact(index, { note: e.target.value })} />
              </Field>
            </div>
            <IconButton
              icon="trash"
              label={t('form.removeContact')}
              className="emg-remove"
              onClick={() => set('contacts', state.contacts.filter((_, i) => i !== index))}
            />
          </div>
        ))}
        <Button size="small" icon="plus" onClick={() => set('contacts', [...state.contacts, emptyContact()])}>
          {t('form.addContact')}
        </Button>
      </fieldset>

      <fieldset className="emg-fieldset" disabled={!canWrite || mutation.isPending}>
        <legend>{t('form.organDonation')}</legend>
        <Field label={t('fields.organDonation')} hint={t('fields.organDonationHint')}>
          <Select
            value={state.organDonation}
            placeholder={t('fields.notStated')}
            options={ORGAN_DONATION.map((value) => ({ value, label: t(`organDonation.${value}`) }))}
            onChange={(e) => set('organDonation', e.target.value as OrganDonation | '')}
          />
        </Field>
        <Field label={t('fields.organDonationDetail')} hint={t('fields.organDonationDetailHint')}>
          <Input value={state.organDonationDetail} maxLength={300} onChange={(e) => set('organDonationDetail', e.target.value)} />
        </Field>
        <Field label={t('fields.organDonationLocation')} hint={t('fields.organDonationLocationHint')}>
          <Input value={state.organDonationLocation} maxLength={200} onChange={(e) => set('organDonationLocation', e.target.value)} />
        </Field>
      </fieldset>

      <fieldset className="emg-fieldset" disabled={!canWrite || mutation.isPending}>
        <legend>{t('form.implants')}</legend>
        {state.implants.length === 0 && <p className="muted small">{t('form.noImplants')}</p>}
        {state.implants.map((implant, index) => (
          <div key={index} className="emg-row card">
            <div className="field-row">
              <Field label={t('fields.implantName')}>
                <Input value={implant.name} maxLength={200} onChange={(e) => setImplant(index, { name: e.target.value })} />
              </Field>
              <Field label={t('fields.implantSite')}>
                <Input value={implant.bodySite} onChange={(e) => setImplant(index, { bodySite: e.target.value })} />
              </Field>
            </div>
            <div className="field-row">
              <Field label={t('fields.implantDate')} hint={t('fields.partialDateHint')}>
                <Input value={implant.implantedOn} onChange={(e) => setImplant(index, { implantedOn: e.target.value })} />
              </Field>
              <Field label={t('fields.implantMri')} hint={t('fields.implantMriHint')}>
                <Input value={implant.mriInfo} onChange={(e) => setImplant(index, { mriInfo: e.target.value })} />
              </Field>
            </div>
            <Checkbox
              label={t('fields.implantPassport')}
              checked={implant.passport}
              onChange={(e) => setImplant(index, { passport: e.target.checked })}
            />
            <Field label={t('fields.implantNote')}>
              <Input value={implant.note} onChange={(e) => setImplant(index, { note: e.target.value })} />
            </Field>
            <IconButton
              icon="trash"
              label={t('form.removeImplant')}
              className="emg-remove"
              onClick={() => set('implants', state.implants.filter((_, i) => i !== index))}
            />
          </div>
        ))}
        <Button size="small" icon="plus" onClick={() => set('implants', [...state.implants, emptyImplant()])}>
          {t('form.addImplant')}
        </Button>
      </fieldset>

      <fieldset className="emg-fieldset" disabled={!canWrite || mutation.isPending}>
        <legend>{t('form.more')}</legend>
        <Field label={t('fields.directives')} hint={t('fields.directivesHint')}>
          <Textarea rows={2} value={state.directives} onChange={(e) => set('directives', e.target.value)} />
        </Field>
        <Field label={t('fields.notes')} hint={t('fields.notesHint')}>
          <Textarea rows={3} value={state.notes} onChange={(e) => set('notes', e.target.value)} />
        </Field>
      </fieldset>

      {mutation.error && (
        <p className="field-error" role="alert">
          {errorMessage(mutation.error, t)}
        </p>
      )}
      {canWrite && (
        <Button type="submit" variant="primary" busy={mutation.isPending}>
          {t('common:actions.save')}
        </Button>
      )}
    </form>
  )
}
