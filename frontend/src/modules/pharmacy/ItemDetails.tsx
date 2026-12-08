/**
 * Right sidebar of the Hausapotheke: "Details" (key/value list + quick actions) and "Quelle" (how the package
 * was recorded, the unchanged scanned code, the photo document). Record only - no statement about usability.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, formatDateTime, formatNumber, todayIso } from '@/core/format'
import type { Person } from '@/core/persons/PersonProvider'
import { Badge, Button, KeyValue, useToast } from '@/core/ui'
import { formatPzn } from '@/modules/medications/shared'
import { deleteItem, invalidateAfterChange, updateItem, type ItemStatus, type PharmacyItem, type PharmacyItemUpdate } from './api'
import { expiryText, openedUntilText, OwnerBadge, pharmacyError, StateBadge, StatusBadge } from './shared'

type QuickAction = 'openedToday' | 'usedUp' | 'disposed' | 'restock'
type Row = [ReactNode, ReactNode]

export interface ItemDetailsProps {
  item: PharmacyItem
  persons: Person[]
  canWrite: boolean
  onEdit: () => void
  onDeleted: () => void
}

export function ItemDetails({ item, persons, canWrite, onEdit, onDeleted }: ItemDetailsProps) {
  const { t } = useTranslation('pharmacy')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)

  const patch = useMutation({
    mutationFn: ({ body }: { action: QuickAction; body: PharmacyItemUpdate; undo?: PharmacyItemUpdate }) => updateItem(item.id, body),
    onSuccess: async (_saved, { action, undo }) => {
      await invalidateAfterChange(queryClient)
      toast(
        t(`toast.${action}`),
        undo
          ? {
              action: {
                label: t('common:actions.undo'),
                onClick: () => void updateItem(item.id, undo).then(() => invalidateAfterChange(queryClient)),
              },
            }
          : undefined,
      )
    },
    onError: (error) => toast(pharmacyError(error, t), { tone: 'error' }),
  })

  const remove = useMutation({
    mutationFn: () => deleteItem(item.id),
    onSuccess: async () => {
      await invalidateAfterChange(queryClient)
      toast(t('toast.deleted'))
      onDeleted()
    },
    onError: (error) => toast(pharmacyError(error, t), { tone: 'error' }),
  })

  const setStatus = (action: QuickAction, status: ItemStatus) =>
    patch.mutate({ action, body: { status }, undo: { status: item.status } })

  const openedUntil = openedUntilText(item, t)
  const remaining =
    item.remaining === null
      ? '–'
      : `${formatNumber(item.remaining)} ${item.unit}${item.remainingCountedOn ? ` · ${t('fields.countedOn', { date: formatDate(item.remainingCountedOn) })}` : ''}`

  return (
    <div className="stack pha-details">
      <div className="pha-details-head">
        <h3>{item.name}</h3>
        {(item.strength || item.form) && <p className="muted small">{[item.strength, item.form].filter(Boolean).join(' · ')}</p>}
        <div className="row wrap">
          <OwnerBadge personId={item.personId} persons={persons} />
          <StateBadge state={item.expiryState} />
          <StatusBadge status={item.status} />
        </div>
      </div>
      <KeyValue
        items={[
          [t('fields.expiry'), <span key="expiry" className="num">{expiryText(item)}</span>],
          ...(openedUntil ? ([[t('fields.effectiveExpiry'), openedUntil]] as Row[]) : []),
          [t('fields.pzn'), item.pzn ? <PznValue key="pzn" pzn={item.pzn} valid={item.pznValid} /> : '–'],
          [t('fields.batch'), item.batch ? <span className="mono">{item.batch}</span> : '–'],
          ...(item.serial ? ([[t('fields.serial'), <span key="serial" className="mono">{item.serial}</span>]] as Row[]) : []),
          [t('fields.quantity'), item.quantity === null ? '–' : `${formatNumber(item.quantity)} ${item.unit}`],
          [t('fields.remaining'), remaining],
          [t('fields.location'), item.location ?? '–'],
          [t('fields.openedAt'), item.openedAt ? formatDate(item.openedAt) : '–'],
          [t('fields.useWithinDays'), item.useWithinDays === null ? '–' : t('details.days', { count: item.useWithinDays })],
          ...(item.personId ? ([[t('fields.medication'), item.medicationName ?? '–']] as Row[]) : []),
          [t('fields.status'), t(`status.${item.status}`)],
          [t('fields.notes'), item.notes ? <span className="pha-pre">{item.notes}</span> : '–'],
        ]}
      />
      {canWrite && (
        <>
          <div className="row wrap pha-quick" role="group" aria-label={t('details.quickActions')}>
            {item.status === 'in_stock' ? (
              <>
                {!item.openedAt && (
                  <Button
                    size="small"
                    icon="check"
                    busy={patch.isPending && patch.variables?.action === 'openedToday'}
                    onClick={() =>
                      patch.mutate({ action: 'openedToday', body: { openedAt: todayIso() }, undo: { openedAt: null } })
                    }
                  >
                    {t('actions.openedToday')}
                  </Button>
                )}
                <Button size="small" onClick={() => setStatus('usedUp', 'used_up')} disabled={patch.isPending}>
                  {t('actions.usedUp')}
                </Button>
                <Button size="small" onClick={() => setStatus('disposed', 'disposed')} disabled={patch.isPending}>
                  {t('actions.disposed')}
                </Button>
              </>
            ) : (
              <Button size="small" icon="refresh" onClick={() => setStatus('restock', 'in_stock')} disabled={patch.isPending}>
                {t('actions.restock')}
              </Button>
            )}
          </div>
          <div className="row wrap">
            <Button icon="pencil" onClick={onEdit}>
              {t('common:actions.edit')}
            </Button>
            {confirming ? (
              <>
                <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
                  {t('actions.confirmDelete')}
                </Button>
                <Button variant="ghost" onClick={() => setConfirming(false)}>
                  {t('common:actions.cancel')}
                </Button>
              </>
            ) : (
              <Button variant="danger" icon="trash" onClick={() => setConfirming(true)}>
                {t('common:actions.delete')}
              </Button>
            )}
          </div>
        </>
      )}
      <p className="muted tiny">{t('recordOnly')}</p>
    </div>
  )
}

function PznValue({ pzn, valid }: { pzn: string; valid: boolean | null }) {
  const { t } = useTranslation('pharmacy')
  return (
    <span className="row wrap pha-pzn">
      <span className="mono">{formatPzn(pzn)}</span>
      {valid === false && (
        <Badge tone="info" title={t('details.pznInvalidHint')}>
          {t('details.pznInvalid')}
        </Badge>
      )}
    </span>
  )
}

/** "Quelle": source kind, scanned raw code (shown verbatim, never parsed here), photo document. */
export function ItemSource({ item }: { item: PharmacyItem }) {
  const { t } = useTranslation('pharmacy')
  const source = ['manual', 'scan', 'photo'].includes(item.source) ? item.source : 'manual'
  return (
    <div className="stack pha-source">
      <h3>{item.name}</h3>
      <KeyValue
        items={[
          [t('source.kindLabel'), t(`source.kind.${source}`)],
          [t('source.created'), formatDateTime(item.createdAt)],
          [t('source.updated'), formatDateTime(item.updatedAt)],
          ...(item.gtin ? ([[t('fields.gtin'), <span key="gtin" className="mono">{item.gtin}</span>]] as Row[]) : []),
        ]}
      />
      <section className="stack pha-raw">
        <h4 className="eyebrow">{t('source.rawCode')}</h4>
        {item.rawCode ? (
          <>
            <pre className="mono pha-raw-code">{item.rawCode}</pre>
            <p className="muted tiny">{t('source.rawCodeHint')}</p>
          </>
        ) : (
          <p className="muted small">{t('source.noRawCode')}</p>
        )}
      </section>
      {item.documentId && (
        <Link to={`/documents/${item.documentId}`} className="pha-doc-link">
          {t('source.document')}
        </Link>
      )}
    </div>
  )
}
