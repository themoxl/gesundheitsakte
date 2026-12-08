import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { todayIso } from '@/core/format'
import { Button, DateInput, Dialog, Field, Input, Select, Textarea, useToast } from '@/core/ui'
import { createExam, updateExam, ecgKeys, KINDS, METRICS, type EcgExam, type EcgWrite } from './api'

export function EcgForm({ exam, personId, personName, onClose, onSaved }: { exam: EcgExam | null; personId: string; personName: string; onClose: () => void; onSaved: (exam: EcgExam) => void }) {
  const { t } = useTranslation('ecg')
  const client = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState<EcgWrite>(() => ({
    performedOn: exam?.performedOn ?? todayIso(), kind: exam?.kind ?? 'resting', title: exam?.title ?? '',
    recordedBy: exam?.recordedBy ?? '', durationMinutes: exam?.durationMinutes ?? null,
    heartRateBpm: exam?.heartRateBpm ?? null, prMs: exam?.prMs ?? null, qrsMs: exam?.qrsMs ?? null,
    qtMs: exam?.qtMs ?? null, qtcMs: exam?.qtcMs ?? null, qtcMethod: exam?.qtcMethod ?? '',
    axisDeg: exam?.axisDeg ?? null, rhythmText: exam?.rhythmText ?? '', findings: exam?.findings ?? '', note: exam?.note ?? '',
  }))
  const set = <K extends keyof EcgWrite>(key: K, value: EcgWrite[K]) => setForm((old) => ({ ...old, [key]: value }))
  const mutation = useMutation({
    mutationFn: () => {
      const body = { ...form, title: form.title.trim() || t(`kind.${form.kind}`) }
      return exam ? updateExam(exam.id, body) : createExam(personId, body)
    },
    onSuccess: async (saved) => {
      await Promise.all([ecgKeys.all, ['thea'], ['timeline'], ['summary']].map((queryKey) => client.invalidateQueries({ queryKey })))
      toast(t('common:state.saved'))
      onSaved(saved)
    },
  })
  return (
    <Dialog open title={`${t(exam ? 'edit' : 'new')} · ${personName}`} onClose={onClose} width={760}
      footer={<><Button variant="ghost" onClick={onClose}>{t('common:actions.cancel')}</Button><Button form="ecg-form" type="submit" variant="primary" busy={mutation.isPending}>{t('common:actions.save')}</Button></>}>
      <form id="ecg-form" className="stack" onSubmit={(e) => { e.preventDefault(); if (form.performedOn) mutation.mutate() }}>
        <div className="ecg-form-grid">
          <Field label={t('fields.performedOn')}><DateInput value={form.performedOn} onValueChange={(v) => set('performedOn', v ?? '')} required /></Field>
          <Field label={t('fields.kind')}><Select value={form.kind} onChange={(e) => set('kind', e.target.value as EcgWrite['kind'])} options={KINDS.map((kind) => ({ value: kind, label: t(`kind.${kind}`) }))} /></Field>
          <Field label={t('fields.title')}><Input value={form.title} maxLength={200} placeholder={t(`kind.${form.kind}`)} onChange={(e) => set('title', e.target.value)} /></Field>
          <Field label={t('fields.recordedBy')}><Input value={form.recordedBy ?? ''} maxLength={200} onChange={(e) => set('recordedBy', e.target.value)} /></Field>
        </div>
        <h3>{t('measurements')}</h3>
        <p className="muted small">{t('formHint')}</p>
        <div className="ecg-form-grid ecg-form-metrics">
          {METRICS.map(({ key, unit }) => <Field key={key} label={`${t(`fields.${key}`)} (${unit})`}>
            <Input type="number" step="any" min={key === 'axisDeg' ? undefined : 0} value={form[key] ?? ''} onChange={(e) => set(key, e.target.value === '' ? null : e.target.valueAsNumber)} />
          </Field>)}
          <Field label={t('fields.qtcMethod')}><Input value={form.qtcMethod ?? ''} maxLength={100} onChange={(e) => set('qtcMethod', e.target.value)} /></Field>
        </div>
        <Field label={t('fields.rhythmText')}><Input value={form.rhythmText ?? ''} maxLength={300} onChange={(e) => set('rhythmText', e.target.value)} /></Field>
        <Field label={t('fields.findings')}><Textarea rows={5} value={form.findings ?? ''} maxLength={30000} onChange={(e) => set('findings', e.target.value)} /></Field>
        <Field label={t('fields.note')}><Textarea rows={2} value={form.note ?? ''} maxLength={30000} onChange={(e) => set('note', e.target.value)} /></Field>
        {mutation.error && <p className="field-error" role="alert">{errorMessage(mutation.error, t)}</p>}
      </form>
    </Dialog>
  )
}
