/** Ausweise und Pässe – wo liegt was: kind, label, storage place and an optional scan (linked document). */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { Button, Field, Icon, Input, KeyValue, PersonBadge, Select, Textarea, useToast } from '@/core/ui'
import { createPass, invalidateProfile, orNull, PASS_KINDS, updatePass, type Pass, type PassKind } from './api'
import { DocThumb, DocumentPicker } from './parts'

export function PassList({ items, selectedId, onSelect }: { items: Pass[]; selectedId: string | null; onSelect: (pass: Pass) => void }) {
  const { t } = useTranslation('profile')
  return (
    <ul className="prf-list">
      {items.map((pass) => (
        <li key={pass.id}>
          <button type="button" className="prf-item" aria-current={pass.id === selectedId ? 'true' : undefined} onClick={() => onSelect(pass)}>
            <span className="prf-item-main">
              <span className="prf-item-title">
                <strong>{t(`passKind.${pass.kind}`)}</strong>
                {pass.label && <span className="muted">{pass.label}</span>}
              </span>
              <span className={pass.location ? 'prf-item-meta' : 'prf-item-meta muted'}>
                <Icon name="box" /> {pass.location ?? t('pass.noLocation')}
              </span>
            </span>
            {pass.document && (
              <span className="prf-item-side" aria-hidden="true">
                <Icon name="document" />
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

export function PassDetails({ pass, canWrite, onEdit, onDelete }: { pass: Pass; canWrite: boolean; onEdit: () => void; onDelete: () => void }) {
  const { t } = useTranslation('profile')
  return (
    <div className="stack">
      <div className="row prf-form-head">
        <h3>{pass.label ? `${t(`passKind.${pass.kind}`)} · ${pass.label}` : t(`passKind.${pass.kind}`)}</h3>
      </div>
      <KeyValue
        items={[
          [t('fields.location'), pass.location ?? t('pass.noLocation')],
          [t('fields.note'), pass.note],
        ]}
      />
      {pass.document && (
        <div className="prf-thumbs">
          <DocThumb doc={pass.document} large />
        </div>
      )}
      {canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          <Button variant="danger" icon="trash" onClick={onDelete}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
    </div>
  )
}

interface PassState {
  kind: PassKind
  label: string
  location: string
  note: string
  documentId: string | null
}

export interface PassFormProps {
  personId: string
  personName: string
  personColor?: string | null
  /** `null` = create */
  pass: Pass | null
  onSaved: (pass: Pass) => void
  onCancel: () => void
}

export function PassForm({ personId, personName, personColor, pass, onSaved, onCancel }: PassFormProps) {
  const { t } = useTranslation('profile')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState<PassState>(() => ({
    kind: pass?.kind ?? 'impfpass',
    label: pass?.label ?? '',
    location: pass?.location ?? '',
    note: pass?.note ?? '',
    documentId: pass?.document?.id ?? null,
  }))
  const set = (patch: Partial<PassState>) => setForm((f) => ({ ...f, ...patch }))
  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        kind: form.kind,
        label: orNull(form.label),
        location: orNull(form.location),
        note: orNull(form.note),
        documentId: form.documentId,
      }
      return pass ? updatePass(pass.id, body) : createPass({ ...body, personId })
    },
    onSuccess: async (saved) => {
      await invalidateProfile(queryClient)
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }
  const title = t(pass ? 'pass.editTitle' : 'pass.createTitle')
  return (
    <form className="prf-form stack" onSubmit={submit} aria-label={title}>
      <div className="row prf-form-head">
        <h3>{title}</h3>
        <PersonBadge name={personName} color={personColor} />
      </div>
      <Field label={t('fields.passKind')}>
        <Select
          value={form.kind}
          options={PASS_KINDS.map((k) => ({ value: k, label: t(`passKind.${k}`) }))}
          onChange={(e) => set({ kind: e.target.value as PassKind })}
        />
      </Field>
      <Field label={t('fields.label')} hint={t('fields.labelHint')}>
        <Input value={form.label} onChange={(e) => set({ label: e.target.value })} maxLength={200} />
      </Field>
      <Field label={t('fields.location')} hint={t('fields.locationHint')}>
        <Input value={form.location} onChange={(e) => set({ location: e.target.value })} maxLength={300} />
      </Field>
      <Field label={t('fields.note')}>
        <Textarea rows={2} value={form.note} onChange={(e) => set({ note: e.target.value })} />
      </Field>
      <DocumentPicker
        personId={personId}
        label={t('fields.scan')}
        value={form.documentId}
        current={pass?.document}
        onChange={(documentId) => set({ documentId })}
      />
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
