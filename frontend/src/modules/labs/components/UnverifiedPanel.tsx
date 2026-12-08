/**
 * Unconfirmed lab values (AI-extracted or explicitly left unconfirmed in the review): violet dashed,
 * never part of matrix or charts until a human confirms them here.
 */
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { Button, Checkbox, Icon, useToast } from '@/core/ui'
import { labErrorMessage, useInvalidateLabs, useUnverified, verifyValues } from '../api'
import { formatValueWithUnit } from '../units'

export function UnverifiedPanel({ personId, canWrite }: { personId: string; canWrite: boolean }) {
  const { t } = useTranslation('labs')
  const toast = useToast()
  const invalidate = useInvalidateLabs()
  const query = useUnverified(personId)
  const [expanded, setExpanded] = useState(false)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const items = query.data?.items ?? []
  const verify = useMutation({
    mutationFn: (ids: string[]) => verifyValues(ids),
    onSuccess: async (result) => {
      setPicked(new Set())
      await invalidate()
      toast(t('unverified.done', { count: result.verified }))
    },
    onError: (error) => toast(labErrorMessage(error, t), { tone: 'error' }),
  })
  if (items.length === 0) return null
  const toggle = (id: string) =>
    setPicked((set) => {
      const next = new Set(set)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  return (
    <section className="lab-unverified" aria-label={t('unverified.title')}>
      <button type="button" className="lab-unverified-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {t('unverified.count', { count: query.data?.total ?? items.length })}
        <Icon name={expanded ? 'chevron-down' : 'chevron-right'} />
      </button>
      {expanded && (
        <div className="lab-unverified-content">
          <p className="tiny muted">{t('unverified.hint')}</p>
          {canWrite && (
            <div className="row wrap">
              <Button size="small" disabled={picked.size === 0} busy={verify.isPending} onClick={() => verify.mutate([...picked])}>
                {t('unverified.confirmSelected', { count: picked.size })}
              </Button>
              <Button size="small" busy={verify.isPending} onClick={() => verify.mutate(items.map((i) => i.id))}>
                {t('unverified.confirmAll')}
              </Button>
            </div>
          )}
          <ul className="lab-unverified-list">
            {items.map((item) => (
              <li key={item.id} className="lab-ki">
                {canWrite ? (
                  <Checkbox
                    label={<span>{item.name}</span>}
                    checked={picked.has(item.id)}
                    onChange={() => toggle(item.id)}
                  />
                ) : (
                  <span>{item.name}</span>
                )}
                <span className="num">{formatValueWithUnit(item, item.decimals)}</span>
                <span className="tiny muted">{formatDate(item.collectedOn)}</span>
                {item.rawValue && <span className="tiny muted">„{item.rawValue}“</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
