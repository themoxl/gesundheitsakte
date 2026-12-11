/**
 * Family members: list, create (dialog), edit in the right sidebar, delete (type the slug), access grants
 * for members (admins). Colours are stored as index tokens person-1..6 (docs/design.md §4 "Personen").
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type CSSProperties, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap, type Schemas } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useTheaContext } from '@/core/thea'
import {
  Badge,
  Button,
  Checkbox,
  DateInput,
  Dialog,
  EmptyState,
  Field,
  IconButton,
  Input,
  LoadingLine,
  personColorVar,
  Select,
  Table,
  Textarea,
  useToast,
} from '@/core/ui'
import { personKeys, useActivePerson, usePersonsQuery, type Person } from './PersonProvider'

type Sex = NonNullable<Schemas['PersonRead']['sexForReference']>
type Contact = Schemas['EmergencyContact-Input']
type AccessLevel = 'none' | 'read' | 'write'
const COLORS = ['person-1', 'person-2', 'person-3', 'person-4', 'person-5', 'person-6']

function useInvalidatePersons() {
  const queryClient = useQueryClient()
  return async () => {
    await queryClient.invalidateQueries({ queryKey: personKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
}

export function ColorPicker({ value, onChange, label }: { value: string; onChange: (color: string) => void; label: string }) {
  return (
    <div className="color-pick" role="radiogroup" aria-label={label}>
      {COLORS.map((color, index) => (
        <button
          key={color}
          type="button"
          role="radio"
          aria-checked={value === color}
          aria-label={`${label} ${index + 1}`}
          title={`${label} ${index + 1}`}
          className="color-swatch"
          style={{ '--person': personColorVar(color) } as CSSProperties}
          onClick={() => onChange(color)}
        />
      ))}
    </div>
  )
}

function ContactsEditor({ contacts, onChange }: { contacts: Contact[]; onChange: (contacts: Contact[]) => void }) {
  const { t } = useTranslation('persons')
  const update = (index: number, patch: Partial<Contact>) => onChange(contacts.map((c, i) => (i === index ? { ...c, ...patch } : c)))
  return (
    <fieldset className="contacts-editor">
      <legend className="field-label">{t('fields.emergencyContacts')}</legend>
      {contacts.length === 0 && <p className="tiny muted">{t('contacts.none')}</p>}
      {contacts.map((contact, index) => (
        <div key={index} className="contact-row">
          <Input aria-label={t('contacts.name')} placeholder={t('contacts.name')} value={contact.name} onChange={(e) => update(index, { name: e.target.value })} required />
          <Input aria-label={t('contacts.relation')} placeholder={t('contacts.relation')} value={contact.relation} onChange={(e) => update(index, { relation: e.target.value })} />
          <Input aria-label={t('contacts.phone')} placeholder={t('contacts.phone')} type="tel" value={contact.phone} onChange={(e) => update(index, { phone: e.target.value })} />
          <IconButton icon="trash" label={t('contacts.remove')} onClick={() => onChange(contacts.filter((_, i) => i !== index))} />
        </div>
      ))}
      <Button size="small" icon="plus" onClick={() => onChange([...contacts, { name: '', relation: '', phone: '', note: '' }])}>
        {t('contacts.add')}
      </Button>
    </fieldset>
  )
}

interface FormState {
  displayName: string
  birthDate: string | null
  sexForReference: Sex | ''
  bloodGroup: string
  color: string
  emergencyContacts: Contact[]
  notes: string
  localOnly: boolean
}

function toForm(p: Person): FormState {
  return {
    displayName: p.displayName,
    birthDate: p.birthDate,
    sexForReference: p.sexForReference ?? '',
    bloodGroup: p.bloodGroup ?? '',
    color: p.color,
    emergencyContacts: p.emergencyContacts.map((c) => ({ name: c.name, relation: c.relation, phone: c.phone, note: c.note })),
    notes: p.notes ?? '',
    localOnly: p.localOnly,
  }
}

function AccessGrants({ person }: { person: Person }) {
  const { t } = useTranslation('persons')
  const toast = useToast()
  const queryClient = useQueryClient()
  const users = useQuery({ queryKey: ['auth', 'users'], queryFn: () => unwrap(api.GET('/api/v1/auth/users')) })
  const members = (users.data?.items ?? []).filter((u) => u.role === 'member')
  const change = useMutation({
    mutationFn: ({ user, level }: { user: Schemas['UserRead']; level: AccessLevel }) => {
      const others = user.personAccess.filter((a) => a.personId !== person.id).map((a) => ({ personId: a.personId, level: a.level }))
      const body = level === 'none' ? others : [...others, { personId: person.id, level }]
      return unwrap(api.PUT('/api/v1/auth/users/{user_id}/access', { params: { path: { user_id: user.id } }, body }))
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['auth', 'users'] })
      toast(t('common:state.saved'))
    },
  })
  return (
    <section className="settings-section">
      <h4>{t('access.title')}</h4>
      <p className="tiny muted">{t('access.hint')}</p>
      {users.isPending && <LoadingLine label={t('common:state.loading')} />}
      {users.data && members.length === 0 && <p className="tiny muted">{t('access.noMembers')}</p>}
      {members.map((user) => {
        const level: AccessLevel = user.personAccess.find((a) => a.personId === person.id)?.level ?? 'none'
        return (
          <div key={user.id} className="access-row">
            <span>
              {user.displayName || user.username} <span className="tiny muted">@{user.username}</span>
            </span>
            <Select
              aria-label={t('access.levelFor', { name: user.username })}
              value={level}
              disabled={change.isPending}
              onChange={(e) => change.mutate({ user, level: e.target.value as AccessLevel })}
              options={(['none', 'read', 'write'] as const).map((l) => ({ value: l, label: t(`access.levels.${l}`) }))}
            />
          </div>
        )
      })}
      {change.error && <p className="field-error">{errorMessage(change.error, t)}</p>}
    </section>
  )
}

function DeletePerson({ person, onDeleted }: { person: Person; onDeleted: () => void }) {
  const { t } = useTranslation('persons')
  const toast = useToast()
  const invalidate = useInvalidatePersons()
  const [open, setOpen] = useState(false)
  const [confirm, setConfirm] = useState('')
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/persons/{person_id}', { params: { path: { person_id: person.id }, query: { confirm } } })),
    onSuccess: async () => {
      setOpen(false)
      await invalidate()
      toast(t('common:state.deleted'))
      onDeleted()
    },
  })
  return (
    <>
      <Button variant="danger" icon="trash" onClick={() => setOpen(true)}>
        {t('delete.button')}
      </Button>
      <Dialog
        open={open}
        title={t('delete.title', { name: person.displayName })}
        onClose={() => setOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" disabled={confirm !== person.slug} busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('delete.confirmButton')}
            </Button>
          </>
        }
      >
        <p className="note-strip warning">
          <span>{t('delete.warning')}</span>
        </p>
        <Field label={t('delete.typeSlug', { slug: person.slug })}>
          <Input value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
        </Field>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </>
  )
}

function PersonEditor({ person, onDeleted }: { person: Person; onDeleted: () => void }) {
  const { t } = useTranslation('persons')
  const { isAdmin } = useAuth()
  const toast = useToast()
  const invalidate = useInvalidatePersons()
  const [form, setForm] = useState<FormState>(() => toForm(person))
  const set = (patch: Partial<FormState>) => setForm((f) => ({ ...f, ...patch }))
  const readOnly = !person.canWrite
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PATCH('/api/v1/persons/{person_id}', {
          params: { path: { person_id: person.id } },
          body: {
            displayName: form.displayName.trim(),
            birthDate: form.birthDate,
            sexForReference: form.sexForReference || null,
            bloodGroup: form.bloodGroup.trim() || null,
            color: form.color,
            emergencyContacts: form.emergencyContacts.filter((c) => c.name.trim()),
            notes: form.notes.trim() || null,
            localOnly: form.localOnly,
          },
        }),
      ),
    onSuccess: async () => {
      await invalidate()
      toast(t('common:state.saved'))
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  return (
    <div className="stack">
      <form onSubmit={submit}>
        <fieldset disabled={readOnly} className="plain-fieldset">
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
              onChange={(e) => set({ sexForReference: e.target.value as Sex | '' })}
              placeholder={t('fields.notSet')}
              options={(['female', 'male', 'unspecified'] as const).map((s) => ({ value: s, label: t(`sex.${s}`) }))}
            />
          </Field>
          <div className="field">
            <span className="field-label">{t('fields.color')}</span>
            <ColorPicker value={form.color} onChange={(color) => set({ color })} label={t('fields.color')} />
          </div>
          <ContactsEditor contacts={form.emergencyContacts} onChange={(emergencyContacts) => set({ emergencyContacts })} />
          <Field label={t('fields.notes')}>
            <Textarea value={form.notes} onChange={(e) => set({ notes: e.target.value })} />
          </Field>
          <div className="field">
            <Checkbox label={t('fields.localOnly')} checked={form.localOnly} onChange={(e) => set({ localOnly: e.target.checked })} />
            <small className="field-hint">{t('fields.localOnlyHint')}</small>
          </div>
        </fieldset>
        {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
        {readOnly ? (
          <p className="tiny muted">{t('readOnly')}</p>
        ) : (
          <Button type="submit" variant="primary" busy={save.isPending}>
            {t('common:actions.save')}
          </Button>
        )}
      </form>
      {isAdmin && <AccessGrants person={person} />}
      {isAdmin && (
        <section className="settings-section">
          <DeletePerson person={person} onDeleted={onDeleted} />
        </section>
      )}
    </div>
  )
}

function CreatePersonDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (p: Person) => void }) {
  const { t } = useTranslation('persons')
  const invalidate = useInvalidatePersons()
  const [displayName, setDisplayName] = useState('')
  const [birthDate, setBirthDate] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/persons', { body: { displayName: displayName.trim(), birthDate, localOnly: false, sortOrder: 0 } })),
    onSuccess: async (person) => {
      await invalidate()
      setDisplayName('')
      setBirthDate(null)
      onCreated(person)
    },
  })
  return (
    <Dialog
      open={open}
      title={t('create.title')}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" type="submit" form="create-person" busy={create.isPending} disabled={!displayName.trim()}>
            {t('common:actions.create')}
          </Button>
        </>
      }
    >
      <form
        id="create-person"
        onSubmit={(e) => {
          e.preventDefault()
          if (displayName.trim()) create.mutate()
        }}
      >
        <Field label={t('fields.displayName')}>
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} required autoFocus maxLength={120} />
        </Field>
        <Field label={t('fields.birthDate')}>
          <DateInput value={birthDate} onValueChange={setBirthDate} />
        </Field>
        {create.error && <p className="field-error">{errorMessage(create.error, t)}</p>}
      </form>
    </Dialog>
  )
}

export default function PersonsPage() {
  const { t } = useTranslation('persons')
  const { isAdmin } = useAuth()
  const { setPersonId } = useActivePerson()
  const query = usePersonsQuery()
  const [selected, setSelected] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const persons = query.data?.items ?? []
  const current = persons.find((p) => p.id === selected) ?? null
  useTheaContext({
    module: 'persons',
    screen: current ? 'detail' : 'list',
    personId: current?.id ?? null,
    viewText: current ? `${t('nav.title')} › ${current.displayName}` : t('nav.title'),
  })

  return (
    <Page
      title={t('nav.title')}
      actions={
        isAdmin && (
          <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
            {t('create.button')}
          </Button>
        )
      }
    >
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState error icon="alert" title={errorMessage(query.error, t)} />}
      {query.data && (
        <Table
          rows={persons}
          rowKey={(p) => p.id}
          selectedKey={selected}
          onRowClick={(p) => setSelected(p.id)}
          caption={t('nav.title')}
          empty={
            <EmptyState
              icon="users"
              title={t('empty')}
              text={isAdmin ? t('emptyText') : t('emptyMember')}
              action={
                isAdmin && (
                  <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
                    {t('create.button')}
                  </Button>
                )
              }
            />
          }
          columns={[
            {
              key: 'name',
              header: t('fields.displayName'),
              render: (p) => (
                <span className="row">
                  <span className="person-dot" style={{ '--person': personColorVar(p.color) } as CSSProperties} aria-hidden="true" />
                  <strong>{p.displayName}</strong>
                </span>
              ),
            },
            { key: 'birthDate', header: t('fields.birthDate'), render: (p) => formatDate(p.birthDate) },
            { key: 'bloodGroup', header: t('fields.bloodGroup'), render: (p) => p.bloodGroup ?? '–' },
            {
              key: 'flags',
              header: '',
              render: (p) => (
                <span className="row">
                  {p.localOnly && <Badge tone="info">{t('badges.localOnly')}</Badge>}
                  {!p.canWrite && <Badge tone="neutral">{t('badges.readOnly')}</Badge>}
                </span>
              ),
            },
          ]}
        />
      )}
      {current && (
        <ContextPanel
          selectionKey={current.id}
          tabs={[
            { id: 'details', content: <PersonEditor key={current.id} person={current} onDeleted={() => setSelected(null)} /> },
            { id: 'notes', content: <NotesPanel targetType="person" targetId={current.id} canWrite={current.canWrite} /> },
          ]}
        />
      )}
      <CreatePersonDialog
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(person) => {
          setCreating(false)
          setSelected(person.id)
          setPersonId(person.id)
        }}
      />
    </Page>
  )
}
