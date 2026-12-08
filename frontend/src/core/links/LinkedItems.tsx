/**
 * `<LinkedItems type id canWrite />` – everything linked to one entity, grouped by relation, with
 * "Verknüpfen" (LinkDialog) and remove (+ undo). Stable public component for modules (import from '@/core/links').
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Button, cx, IconButton, LoadingLine, useToast } from '@/core/ui'
import { createLink, deleteLink, linkErrorMessage, linksKeys, relationLabel, typeLabel, useLinkedItems, type LinkedItem } from './api'
import { LinkDialog } from './LinkDialog'
import './links.css'

export interface LinkedItemsProps {
  /** Registered entity type (`document`, `allergy`, `condition` …) */
  type: string
  id: string
  canWrite?: boolean
  /** Owner of the entity: scopes the search in the link dialog */
  personId?: string | null
  /** Smaller layout without heading (e.g. inside a table row detail) */
  compact?: boolean
}

export function LinkedItems({ type, id, canWrite = false, personId = null, compact = false }: LinkedItemsProps) {
  const { t } = useTranslation('links')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [dialog, setDialog] = useState(false)
  const items = useLinkedItems(type, id)

  const groups = useMemo(() => {
    const map = new Map<string, LinkedItem[]>()
    for (const item of items.data?.items ?? []) map.set(item.relation, [...(map.get(item.relation) ?? []), item])
    return [...map.entries()]
  }, [items.data])

  const invalidate = async (other?: LinkedItem) => {
    await queryClient.invalidateQueries({ queryKey: linksKeys.item(type, id) })
    if (other) await queryClient.invalidateQueries({ queryKey: linksKeys.item(other.type, other.id) })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
  }

  const restore = async (item: LinkedItem) => {
    try {
      await createLink(
        item.direction === 'out'
          ? { fromType: type, fromId: id, toType: item.type, toId: item.id, relation: item.relation }
          : { fromType: item.type, fromId: item.id, toType: type, toId: id, relation: item.relation },
      )
      await invalidate(item)
    } catch (error) {
      toast(linkErrorMessage(error, t), { tone: 'error' })
    }
  }

  const remove = useMutation({
    mutationFn: (item: LinkedItem) => deleteLink(item.linkId),
    onSuccess: async (_data, item) => {
      await invalidate(item)
      toast(t('removed'), { action: { label: t('common:actions.undo'), onClick: () => void restore(item) } })
    },
    onError: (error) => toast(linkErrorMessage(error, t), { tone: 'error' }),
  })

  return (
    <section className={cx('lnk-panel', compact && 'compact')} aria-label={t('title')}>
      {!compact && (
        <div className="lnk-head">
          <h4>{t('title')}</h4>
          {canWrite && (
            <Button size="small" icon="link" onClick={() => setDialog(true)}>
              {t('add')}
            </Button>
          )}
        </div>
      )}
      {items.isPending && <LoadingLine label={t('common:state.loading')} />}
      {items.isError && <p className="tiny muted">{t('loadError')}</p>}
      {items.data && groups.length === 0 && <p className="tiny muted">{t('empty')}</p>}
      {groups.map(([relation, list]) => (
        <div key={relation} className="lnk-group">
          <div className="eyebrow">{relationLabel(t, relation)}</div>
          <ul className="lnk-list">
            {list.map((item) => (
              <li key={item.linkId} className={cx('lnk-item', !item.exists && 'is-missing')}>
                <span className="lnk-dir" title={t(`direction.${item.direction === 'in' ? 'in' : 'out'}`)} aria-hidden="true">
                  {item.direction === 'in' ? '←' : '→'}
                </span>
                <span className="lnk-label">
                  {item.exists && item.url ? <Link to={item.url}>{item.label}</Link> : <span>{item.label}</span>}
                  <span className="tiny muted">
                    {' · '}
                    {item.exists ? typeLabel(t, item.type) : t('missing')}
                  </span>
                  <span className="sr-only">{t(`direction.${item.direction === 'in' ? 'in' : 'out'}`)}</span>
                </span>
                {canWrite && (
                  <IconButton
                    icon="x"
                    label={t('remove', { label: item.label })}
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(item)}
                  />
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {compact && canWrite && (
        <Button size="small" variant="ghost" icon="link" onClick={() => setDialog(true)}>
          {t('add')}
        </Button>
      )}
      {canWrite && <LinkDialog open={dialog} onClose={() => setDialog(false)} from={{ type, id }} personId={personId} />}
    </section>
  )
}
