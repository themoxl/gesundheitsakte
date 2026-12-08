/** Right sidebar content for one diagnosis: Details (with edit/delete) and Quelle (linked documents). */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { Badge, Button, Dialog, EmptyState, IconButton, KeyValue, Select, useToast } from '@/core/ui'
import {
  addSource,
  conditionKeys,
  deleteCondition,
  formatPartial,
  icdStatus,
  listDocuments,
  removeSource,
  type Condition,
  type ConditionStatus,
} from './api'

export function StatusBadge({ status }: { status: ConditionStatus }) {
  const { t } = useTranslation('conditions')
  // No medical alarm colours: active = plain emphasis, suspected = warn tone with its text, others muted
  if (status === 'suspected') return <Badge tone="warn">{t('status.suspected')}</Badge>
  return (
    <Badge tone="neutral" className={status === 'active' ? 'cond-active' : undefined}>
      {t(`status.${status}`)}
    </Badge>
  )
}

export function ConditionDetails({
  condition,
  canWrite,
  onEdit,
  onDeleted,
}: {
  condition: Condition
  canWrite: boolean
  onEdit: () => void
  onDeleted: () => void
}) {
  const { t } = useTranslation('conditions')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)
  const icd = useQuery({ queryKey: conditionKeys.icdStatus, queryFn: icdStatus, staleTime: 300_000 })
  const remove = useMutation({
    mutationFn: () => deleteCondition(condition.id),
    onSuccess: async () => {
      setConfirming(false)
      await queryClient.invalidateQueries({ queryKey: conditionKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('toast.deleted'))
      onDeleted()
    },
  })
  const version = icd.data?.version
  const official = condition.icd10Title
    ? `${condition.icd10Title} (${version ? t('icd.official', { version }) : t('icd.officialNoVersion')})`
    : null

  return (
    <div className="stack cond-details">
      <h3>{condition.displayText}</h3>
      <KeyValue
        items={[
          [
            t('fields.icd10Code'),
            condition.icd10Code ? (
              <span>
                <span className="mono">{condition.icd10Code}</span>
                {official && <span className="tiny muted cond-official">{official}</span>}
              </span>
            ) : (
              '–'
            ),
          ],
          [t('fields.status'), <StatusBadge key="s" status={condition.status} />],
          [t('fields.onset'), formatPartial(condition.onset) || '–'],
          [t('fields.resolved'), formatPartial(condition.resolved) || '–'],
          [t('fields.recordedOn'), condition.recordedOn ? formatDate(condition.recordedOn) : '–'],
          [t('fields.provider'), condition.providerName ?? condition.providerText ?? '–'],
          [t('fields.note'), condition.note || '–'],
          [t('fields.origin'), t(`origin.${condition.origin}`, { defaultValue: condition.origin })],
          [t('fields.source'), condition.sources.length ? t('source.count', { count: condition.sources.length }) : t('source.none')],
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
        <p>{t('delete.text', { name: condition.displayText })}</p>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export function ConditionSources({ condition, canWrite }: { condition: Condition; canWrite: boolean }) {
  const { t } = useTranslation('conditions')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [choice, setChoice] = useState('')
  const documents = useQuery({
    queryKey: conditionKeys.documents(condition.personId),
    queryFn: () => listDocuments(condition.personId),
    enabled: canWrite,
  })
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: conditionKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }
  const link = useMutation({
    mutationFn: (documentId: string) => addSource(condition.id, documentId),
    onSuccess: async () => {
      setChoice('')
      await refresh()
      toast(t('source.linked'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const unlink = useMutation({
    mutationFn: (documentId: string) => removeSource(condition.id, documentId),
    onSuccess: async () => {
      await refresh()
      toast(t('source.unlinked'))
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const linked = new Set(condition.sources.map((s) => s.id))
  const options = (documents.data?.items ?? [])
    .filter((d) => !linked.has(d.id))
    .map((d) => ({ value: d.id, label: `${d.title || d.originalFilename}${d.documentDate ? ` · ${formatDate(d.documentDate)}` : ''}` }))

  return (
    <div className="stack cond-sources">
      {condition.sources.length === 0 ? (
        <EmptyState compact icon="document" title={t('source.none')} text={canWrite ? t('source.emptyText') : undefined} />
      ) : (
        <ul className="cond-source-list">
          {condition.sources.map((source) => (
            <li key={source.id} className="cond-source-item">
              <Link to={`/documents/${source.id}`}>{source.label || t('source.document')}</Link>
              {canWrite && (
                <IconButton icon="x" label={t('source.unlink')} disabled={unlink.isPending} onClick={() => unlink.mutate(source.id)} />
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && options.length > 0 && (
        <div className="cond-source-add">
          <div className="field">
            <label htmlFor={`cond-src-${condition.id}`}>{t('source.choose')}</label>
            <Select id={`cond-src-${condition.id}`} value={choice} onChange={(e) => setChoice(e.target.value)} options={options} placeholder={t('form.noDocument')} />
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
