/** Doctors, clinics, labs, pharmacies (shared by the family): list + filters, edit in the right sidebar. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap, type Schemas } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, EmptyState, Field, Icon, Input, LoadingLine, Select, Table, Textarea, useToast } from '@/core/ui'

type Provider = Schemas['ProviderRead']
type ProviderKind = NonNullable<Schemas['ProviderCreate']['kind']>
export const PROVIDER_KINDS: ProviderKind[] = ['praxis', 'klinik', 'labor', 'radiologie', 'apotheke', 'sonstige']

interface FormState {
  name: string
  kind: ProviderKind
  specialty: string
  address: string
  phone: string
  email: string
  website: string
  notes: string
}

const emptyForm: FormState = { name: '', kind: 'praxis', specialty: '', address: '', phone: '', email: '', website: '', notes: '' }

function toForm(p: Provider | null): FormState {
  if (!p) return emptyForm
  return {
    name: p.name,
    kind: p.kind,
    specialty: p.specialty ?? '',
    address: p.address ?? '',
    phone: p.phone ?? '',
    email: p.email ?? '',
    website: p.website ?? '',
    notes: p.notes ?? '',
  }
}

const orNull = (value: string) => (value.trim() ? value.trim() : null)

function ProviderForm({ provider, onDone }: { provider: Provider | null; onDone: (saved: Provider | null) => void }) {
  const { t } = useTranslation('providers')
  const { isAdmin } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [form, setForm] = useState<FormState>(() => toForm(provider))
  const set = (patch: Partial<FormState>) => setForm((f) => ({ ...f, ...patch }))

  const body = () => ({
    name: form.name.trim(),
    kind: form.kind,
    specialty: orNull(form.specialty),
    address: orNull(form.address),
    phone: orNull(form.phone),
    email: orNull(form.email),
    website: orNull(form.website),
    notes: orNull(form.notes),
  })
  const save = useMutation({
    mutationFn: () =>
      provider
        ? unwrap(api.PATCH('/api/v1/providers/{provider_id}', { params: { path: { provider_id: provider.id } }, body: body() }))
        : unwrap(api.POST('/api/v1/providers', { body: body() })),
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: ['providers'] })
      toast(t('common:state.saved'))
      onDone(saved)
    },
  })
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/providers/{provider_id}', { params: { path: { provider_id: provider!.id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['providers'] })
      toast(t('common:state.deleted'))
      onDone(null)
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  return (
    <form onSubmit={submit}>
      <h3 className="form-title">{provider ? provider.name : t('new')}</h3>
      <Field label={t('fields.name')}>
        <Input value={form.name} onChange={(e) => set({ name: e.target.value })} required maxLength={200} />
      </Field>
      <Field label={t('fields.kind')}>
        <Select value={form.kind} onChange={(e) => set({ kind: e.target.value as ProviderKind })} options={PROVIDER_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))} />
      </Field>
      <Field label={t('fields.specialty')}>
        <Input value={form.specialty} onChange={(e) => set({ specialty: e.target.value })} />
      </Field>
      <Field label={t('fields.address')}>
        <Textarea value={form.address} onChange={(e) => set({ address: e.target.value })} rows={3} />
      </Field>
      <div className="field-row">
        <Field label={t('fields.phone')}>
          <Input type="tel" value={form.phone} onChange={(e) => set({ phone: e.target.value })} />
        </Field>
        <Field label={t('fields.email')}>
          <Input type="email" value={form.email} onChange={(e) => set({ email: e.target.value })} />
        </Field>
      </div>
      <Field label={t('fields.website')}>
        <Input type="url" value={form.website} onChange={(e) => set({ website: e.target.value })} />
      </Field>
      <Field label={t('fields.notes')}>
        <Textarea value={form.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
      {(save.error || remove.error) && <p className="field-error">{errorMessage(save.error ?? remove.error, t)}</p>}
      <div className="row wrap">
        <Button type="submit" variant="primary" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <Button variant="ghost" onClick={() => onDone(provider)}>
          {t('common:actions.cancel')}
        </Button>
        <span className="spacer" />
        {provider && isAdmin && (
          <Button variant="danger" icon="trash" busy={remove.isPending} onClick={() => remove.mutate()}>
            {t('common:actions.delete')}
          </Button>
        )}
      </div>
    </form>
  )
}

export default function ProvidersPage() {
  const { t } = useTranslation('providers')
  const { isAdmin } = useAuth()
  const [q, setQ] = useState('')
  const [kind, setKind] = useState<ProviderKind | ''>('')
  const [selected, setSelected] = useState<string | 'new' | null>(null)
  useTheaContext({ module: 'providers', screen: 'list', personId: null, viewText: t('nav.title') })

  const query = useQuery({
    queryKey: ['providers', q, kind],
    queryFn: () => unwrap(api.GET('/api/v1/providers', { params: { query: { q: q || undefined, kind: kind || undefined, limit: 1000 } } })),
  })
  const items = query.data?.items ?? []
  const current = selected && selected !== 'new' ? items.find((p) => p.id === selected) ?? null : null

  return (
    <Page
      title={t('nav.title')}
      actions={
        <Button variant="primary" icon="plus" onClick={() => setSelected('new')}>
          {t('new')}
        </Button>
      }
    >
      <div className="toolbar">
        <label className="search">
          <Icon name="search" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('search')} aria-label={t('search')} />
        </label>
        <Select
          className="toolbar-select"
          aria-label={t('fields.kind')}
          value={kind}
          onChange={(e) => setKind(e.target.value as ProviderKind | '')}
          placeholder={t('allKinds')}
          options={PROVIDER_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))}
        />
      </div>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState error icon="alert" title={errorMessage(query.error, t)} />}
      {query.data && (
        <Table
          rows={items}
          rowKey={(p) => p.id}
          selectedKey={selected === 'new' ? null : selected}
          onRowClick={(p) => setSelected(p.id)}
          caption={t('nav.title')}
          empty={
            <EmptyState
              icon="building"
              title={q || kind ? t('noResults') : t('empty')}
              action={
                <Button variant="primary" icon="plus" onClick={() => setSelected('new')}>
                  {t('new')}
                </Button>
              }
            />
          }
          columns={[
            { key: 'name', header: t('fields.name'), render: (p) => <strong>{p.name}</strong> },
            { key: 'kind', header: t('fields.kind'), render: (p) => <Badge tone="neutral">{t(`kinds.${p.kind}`)}</Badge> },
            { key: 'specialty', header: t('fields.specialty'), render: (p) => p.specialty ?? '–' },
            { key: 'phone', header: t('fields.phone'), render: (p) => p.phone ?? '–' },
          ]}
        />
      )}
      {selected && (
        <ContextPanel
          selectionKey={selected}
          tabs={[
            {
              id: 'details',
              content: <ProviderForm key={current?.id ?? 'new'} provider={current} onDone={(saved) => setSelected(saved ? saved.id : null)} />,
            },
            ...(current ? [{ id: 'notes', content: <NotesPanel targetType="provider" targetId={current.id} canWrite={isAdmin} /> }] : []),
          ]}
        />
      )}
    </Page>
  )
}
