/** Right sidebar content: entry Details (edit/delete), Quelle (linked documents), disease details. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { Button, Dialog, EmptyState, IconButton, KeyValue, Select, useToast } from '@/core/ui'
import {
  addSource,
  deleteImmunization,
  immunizationKeys,
  listDocuments,
  localName,
  removeSource,
  UNASSIGNED,
  type Immunization,
  type TargetStatus,
} from './api'
import { ReviewBadge, RuleSource, RuleStatusBadge, useAgeText, useIntervalText } from './RuleStatus'

export function EntryDetails({
  entry,
  canWrite,
  onEdit,
  onDeleted,
}: {
  entry: Immunization
  canWrite: boolean
  onEdit: () => void
  onDeleted: () => void
}) {
  const { t } = useTranslation('immunizations')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)
  const remove = useMutation({
    mutationFn: () => deleteImmunization(entry.id),
    onSuccess: async () => {
      setConfirming(false)
      await queryClient.invalidateQueries({ queryKey: immunizationKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('toast.deleted'))
      onDeleted()
    },
  })
  return (
    <div className="stack imm-details">
      <h3>{entry.vaccineName}</h3>
      <KeyValue
        items={[
          [t('fields.administeredOn'), formatDate(entry.administeredOn)],
          [t('fields.vaccineName'), entry.vaccineName],
          [t('fields.product'), entry.productName ?? t('details.noProduct')],
          [t('fields.targets'), entry.targetNames.length ? entry.targetNames.join(', ') : t('details.noTargets')],
          [t('fields.batch'), entry.batch ? <span className="mono">{entry.batch}</span> : '–'],
          [t('fields.doseNumber'), entry.doseNumber ?? '–'],
          [t('fields.provider'), entry.providerName ?? entry.providerText ?? '–'],
          [t('fields.note'), entry.note || '–'],
          [t('fields.origin'), t(`origin.${entry.origin}`, { defaultValue: entry.origin })],
          [t('fields.source'), entry.sources.length ? t('source.count', { count: entry.sources.length }) : t('source.none')],
        ]}
      />
      {canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          <Button icon="trash" variant="danger" onClick={() => setConfirming(true)}>
            {t('common:actions.delete')}
          </Button>
        </div>
      )}
      <Dialog
        open={confirming}
        title={t('delete.title')}
        onClose={() => setConfirming(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirming(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t('delete.text', { name: entry.vaccineName, date: formatDate(entry.administeredOn) })}</p>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export function EntrySources({ entry, canWrite }: { entry: Immunization; canWrite: boolean }) {
  const { t } = useTranslation('immunizations')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [choice, setChoice] = useState('')
  const documents = useQuery({
    queryKey: immunizationKeys.documents(entry.personId),
    queryFn: () => listDocuments(entry.personId),
    enabled: canWrite,
  })
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: immunizationKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const link = useMutation({
    mutationFn: (documentId: string) => addSource(entry.id, documentId),
    onSuccess: async () => {
      setChoice('')
      await refresh()
      toast(t('source.linked'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const unlink = useMutation({
    mutationFn: (documentId: string) => removeSource(entry.id, documentId),
    onSuccess: async () => {
      await refresh()
      toast(t('source.unlinked'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const linked = new Set(entry.sources.map((s) => s.id))
  const options = (documents.data?.items ?? [])
    .filter((d) => !linked.has(d.id))
    .map((d) => ({ value: d.id, label: `${d.title || d.originalFilename}${d.documentDate ? ` · ${formatDate(d.documentDate)}` : ''}` }))

  return (
    <div className="stack imm-sources">
      {entry.sources.length === 0 ? (
        <EmptyState compact icon="document" title={t('source.none')} text={canWrite ? t('source.emptyText') : undefined} />
      ) : (
        <ul className="imm-source-list">
          {entry.sources.map((source) => (
            <li key={source.id} className="imm-source-item">
              <Link to={`/documents/${source.id}`}>{source.label || t('source.document')}</Link>
              {canWrite && (
                <IconButton icon="x" label={t('source.unlink')} disabled={unlink.isPending} onClick={() => unlink.mutate(source.id)} />
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && options.length > 0 && (
        <div className="imm-source-add">
          <div className="field">
            <label htmlFor={`imm-src-${entry.id}`}>{t('source.choose')}</label>
            <Select id={`imm-src-${entry.id}`} value={choice} onChange={(e) => setChoice(e.target.value)} options={options} placeholder={t('form.noDocument')} />
          </div>
          <Button size="small" icon="link" disabled={!choice} busy={link.isPending} onClick={() => link.mutate(choice)}>
            {t('source.link')}
          </Button>
        </div>
      )}
      {canWrite && documents.data && documents.data.items.length === 0 && <p className="muted small">{t('source.noDocuments')}</p>}
    </div>
  )
}

/** Details of a disease group: every applicable rule with interval/age window, notes and source, plus doses. */
export function DiseaseDetails({ target, onSelectEntry }: { target: TargetStatus; onSelectEntry: (id: string) => void }) {
  const { t, i18n } = useTranslation('immunizations')
  const ageText = useAgeText()
  const intervalText = useIntervalText()
  const name = localName(target.names, i18n.language)
  return (
    <div className="stack imm-details">
      <h3>{name}</h3>
      {target.targetId === UNASSIGNED && <p className="small muted">{t('disease.unassignedHint')}</p>}
      {target.rules.length === 0 && target.targetId !== UNASSIGNED && <p className="small muted">{t('disease.noRule')}</p>}
      {target.rules.map((rule) => (
        <section key={rule.ruleId} className="imm-rule-detail" aria-label={localName(rule.names, i18n.language)}>
          <h4>{localName(rule.names, i18n.language)}</h4>
          <div className="row wrap">
            <RuleStatusBadge rule={rule} />
            {rule.needsReview && <ReviewBadge />}
          </div>
          <KeyValue
            items={[
              [t('rule.kind'), t(`rule.kinds.${rule.kind}`)],
              ...(rule.kind === 'booster' ? [[t('rule.interval'), intervalText(rule) || '–'] as [string, string]] : []),
              ...(rule.kind === 'window' ? [[t('rule.doses'), `${rule.dosesCounted}/${rule.dosesRequired ?? 0}`] as [string, string]] : []),
              [t('rule.age'), ageText(rule) || '–'],
              [t('rule.dueOn'), rule.dueOn ? formatDate(rule.dueOn) : '–'],
            ]}
          />
          {rule.notes && <p className="small">{localName(rule.notes, i18n.language)}</p>}
          {rule.needsReview && <p className="tiny muted">{t('rule.needsReviewHint')}</p>}
          <RuleSource rule={rule} />
        </section>
      ))}
      <h4>{t('disease.dosesTitle')}</h4>
      {target.doses.length === 0 ? (
        <p className="small muted">{t('disease.noDoses')}</p>
      ) : (
        <ol className="imm-doses">
          {[...target.doses].reverse().map((dose) => (
            <li key={dose.id}>
              <button type="button" className="imm-dose" onClick={() => onSelectEntry(dose.id)}>
                <span className="num">{formatDate(dose.administeredOn)}</span>
                <span>{dose.vaccineName}</span>
                {dose.doseNumber !== null && <span className="tiny muted">{t('fields.doseShort', { n: dose.doseNumber })}</span>}
              </button>
            </li>
          ))}
        </ol>
      )}
      <p className="tiny muted">{t('banner.explain')}</p>
    </div>
  )
}
