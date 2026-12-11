/** Right sidebar "Details" of one medication: facts as recorded, schedule history, Reichweite, actions. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, todayIso } from '@/core/format'
import { Badge, Button, Dialog, EmptyState, KeyValue, LoadingLine, useToast } from '@/core/ui'
import {
  deleteMedication,
  getMedication,
  invalidateMedications,
  medicationKeys,
  putSchedule,
  type MedicationDetail,
} from './api'
import { medicationError, reachDetail, ReachBadge, ScheduleDisplay, scheduleText, StatusBadge } from './parts'
import { MedicationInventory } from './MedicationInventory'
import { ScheduleEditor, scheduleFromRead, toScheduleInput, type ScheduleValue } from './ScheduleEditor'

export function useMedicationDetail(id: string | null) {
  return useQuery({ queryKey: medicationKeys.detail(id ?? ''), queryFn: () => getMedication(id!), enabled: !!id })
}

export function MedicationDetails({
  medicationId,
  canWrite,
  onEdit,
  onDeleted,
}: {
  medicationId: string
  canWrite: boolean
  onEdit: (medication: MedicationDetail) => void
  onDeleted: () => void
}) {
  const { t } = useTranslation('medications')
  const queryClient = useQueryClient()
  const toast = useToast()
  const detail = useMedicationDetail(medicationId)
  const [editing, setEditing] = useState<ScheduleValue | null>(null)
  const [confirm, setConfirm] = useState(false)

  const scheduleMutation = useMutation({
    mutationFn: (value: ScheduleValue) => {
      const input = toScheduleInput(value)
      if (!input) throw new Error('empty')
      return putSchedule(medicationId, input)
    },
    onSuccess: async () => {
      await invalidateMedications(queryClient)
      setEditing(null)
      toast(t('form.saved'))
    },
  })
  const deleteMutation = useMutation({
    mutationFn: () => deleteMedication(medicationId),
    onSuccess: async () => {
      setConfirm(false)
      await invalidateMedications(queryClient)
      toast(t('actions.deleted'))
      onDeleted()
    },
  })

  if (detail.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (!detail.data) return <EmptyState compact icon="pill" title={t('empty')} />
  const m = detail.data
  const reach = m.reach
  return (
    <div className="stack med-details">
      <div className="row med-details-head">
        <h3>{[m.name, m.strength].filter(Boolean).join(' ')}</h3>
        <StatusBadge status={m.status} />
        {m.asNeeded && <Badge tone="neutral">{t('fields.asNeeded')}</Badge>}
      </div>
      {m.schedule && (
        <section aria-label={t('fields.schedule')}>
          <div className="row wrap">
            <h4>{t('fields.schedule')}</h4>
            <span className="muted small">{t('fields.since')} {formatDate(m.schedule.validFrom)}</span>
          </div>
          <ScheduleDisplay schedule={m.schedule} />
        </section>
      )}
      <KeyValue
        items={[
          ...(!m.schedule ? [[t('fields.schedule'), m.asNeeded ? t('reach.as_needed') : '-'] as [string, string]] : []),
          [t('fields.ingredients'), m.ingredients.map((i) => [i.name, i.strength].filter(Boolean).join(' ')).join(', ') || null],
          [t('fields.form'), m.form],
          [t('fields.pzn'), m.pzn ? <span className="mono">{m.pzn}</span> : null],
          [t('fields.atc'), m.atc ? `${m.atc}${m.atcName ? ` · ${m.atcName}` : ''}` : null],
          [t('fields.reason'), m.reason],
          [t('fields.prescriber'), m.prescriberLabel],
          [t('fields.start'), m.startDate ? formatDate(m.startDate) : null],
          [t('fields.end'), m.endDate ? formatDate(m.endDate) : null],
          [t('fields.instructions'), m.instructions],
          [t('fields.notes'), m.notes],
        ]}
      />
      <MedicationInventory medicationId={m.id} canWrite={canWrite} />
      {reach && reach.status !== 'inactive' && (
        <section className="med-reach" aria-label={t('fields.reach')}>
          <h4>{t('fields.reach')}</h4>
          <p>
            <ReachBadge reach={reach} />
            {reach.status === 'ok' && reach.reorderBy && <span className="small"> · {t('reach.reorder', { date: formatDate(reach.reorderBy) })}</span>}
          </p>
          {reach.status === 'ok' && <p className="muted tiny">{reachDetail(reach, t)}</p>}
          <p className="muted tiny">{t('reach.hint')}</p>
        </section>
      )}
      {m.schedules.length > 0 && (
        <section aria-label={t('fields.history')}>
          <h4>{t('fields.history')}</h4>
          <ol className="med-history">
            {[...m.schedules].reverse().map((s) => (
              <li key={s.id}>
                <span className="mono">{scheduleText(s, t)}</span>{' '}
                <span className="muted small">
                  {formatDate(s.validFrom)}
                  {s.validTo ? ` – ${formatDate(s.validTo)}` : ''}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {canWrite && editing && (
        <div className="card stack">
          <ScheduleEditor value={editing} onChange={setEditing} />
          {scheduleMutation.error && <p className="field-error">{medicationError(scheduleMutation.error, t)}</p>}
          <div className="row">
            <Button variant="primary" busy={scheduleMutation.isPending} onClick={() => scheduleMutation.mutate(editing)}>
              {t('common:actions.save')}
            </Button>
            <Button variant="ghost" onClick={() => setEditing(null)}>
              {t('common:actions.cancel')}
            </Button>
          </div>
        </div>
      )}
      {canWrite && !editing && (
        <div className="row wrap">
          <Button icon="pencil" onClick={() => onEdit(m)}>
            {t('actions.edit')}
          </Button>
          <Button onClick={() => setEditing(scheduleFromRead(m.schedule, todayIso()))}>{t('actions.changeSchedule')}</Button>
          <Button variant="danger" icon="trash" onClick={() => setConfirm(true)}>
            {t('actions.delete')}
          </Button>
        </div>
      )}
      {m.documentId && (
        <p className="small">
          <Link to={`/documents/${m.documentId}`}>{t('source.document')}</Link>
        </p>
      )}
      <Dialog
        open={confirm}
        title={t('actions.delete')}
        onClose={() => setConfirm(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={deleteMutation.isPending} onClick={() => deleteMutation.mutate()}>
              {t('actions.delete')}
            </Button>
          </>
        }
      >
        <p>{m.name}</p>
      </Dialog>
    </div>
  )
}
