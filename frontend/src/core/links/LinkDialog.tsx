/**
 * "Verknüpfen" dialog: find any entity via the global search API, choose relation and direction,
 * POST /api/v1/links. Cross-person links are refused by the server (and the search is scoped to the person).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, unwrap, type Schemas } from '@/core/api'
import { formatDate } from '@/core/format'
import { Button, Dialog, EmptyState, Field, Icon, LoadingLine, Select, useToast } from '@/core/ui'
import { createLink, linkErrorMessage, linksKeys, moduleLabel, relationLabel, RELATIONS, typeLabel, type EntityKey } from './api'
import './links.css'

type SearchHit = Schemas['SearchHit']

export interface LinkDialogProps {
  open: boolean
  onClose: () => void
  /** The entity the dialog was opened from */
  from: EntityKey
  /** Restrict the search to this person (links between persons are not allowed) */
  personId?: string | null
  onLinked?: () => void
}

function useDebounced<T>(value: T, delay = 300): T {
  const [current, setCurrent] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setCurrent(value), delay)
    return () => window.clearTimeout(timer)
  }, [value, delay])
  return current
}

export function LinkDialog({ open, onClose, from, personId = null, onLinked }: LinkDialogProps) {
  const { t } = useTranslation('links')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [input, setInput] = useState('')
  const [selected, setSelected] = useState<SearchHit | null>(null)
  const [relation, setRelation] = useState<string>('related')
  const [forward, setForward] = useState(true)
  const q = useDebounced(input.trim())

  useEffect(() => {
    if (!open) {
      setInput('')
      setSelected(null)
      setRelation('related')
      setForward(true)
    }
  }, [open])

  const results = useQuery({
    queryKey: ['links', 'search', q, personId],
    queryFn: () => unwrap(api.GET('/api/v1/search', { params: { query: { q, person_id: personId ?? undefined, limit: 40 } } })),
    enabled: open && q.length >= 2,
  })

  const groups = useMemo(() => {
    const map = new Map<string, SearchHit[]>()
    for (const hit of results.data?.items ?? []) {
      if (hit.type === from.type && hit.id === from.id) continue
      map.set(hit.module, [...(map.get(hit.module) ?? []), hit])
    }
    return [...map.entries()]
  }, [results.data, from.type, from.id])

  const link = useMutation({
    mutationFn: (target: SearchHit) =>
      createLink(
        forward
          ? { fromType: from.type, fromId: from.id, toType: target.type, toId: target.id, relation }
          : { fromType: target.type, fromId: target.id, toType: from.type, toId: from.id, relation },
      ),
    onSuccess: async (_data, target) => {
      await queryClient.invalidateQueries({ queryKey: linksKeys.item(from.type, from.id) })
      await queryClient.invalidateQueries({ queryKey: linksKeys.item(target.type, target.id) })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('created'))
      onLinked?.()
      onClose()
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (selected) link.mutate(selected)
  }

  return (
    <Dialog
      open={open}
      title={t('dialog.title')}
      onClose={onClose}
      width={620}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" icon="link" type="submit" form="lnk-dialog-form" disabled={!selected} busy={link.isPending}>
            {t('dialog.submit')}
          </Button>
        </>
      }
    >
      <form id="lnk-dialog-form" className="lnk-dialog" onSubmit={submit}>
        <label className="search lnk-search">
          <Icon name="search" />
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t('dialog.search')}
            aria-label={t('dialog.search')}
            autoFocus
          />
        </label>
        <div className="lnk-results" aria-live="polite">
          {q.length < 2 && <p className="tiny muted">{t('dialog.hint')}</p>}
          {results.isFetching && <LoadingLine label={t('common:state.loading')} />}
          {results.data && groups.length === 0 && q.length >= 2 && !results.isFetching && (
            <EmptyState compact icon="search" title={t('dialog.none', { q })} />
          )}
          {groups.map(([module, hits]) => (
            <section key={module} className="lnk-group">
              <div className="eyebrow">
                {moduleLabel(t, module)} <span className="muted">{hits.length}</span>
              </div>
              <ul className="lnk-hits">
                {hits.map((hit) => {
                  const active = selected?.type === hit.type && selected.id === hit.id
                  return (
                    <li key={`${hit.type}:${hit.id}`}>
                      <button type="button" className="lnk-hit" aria-pressed={active} onClick={() => setSelected(hit)}>
                        <span className="lnk-hit-title">{hit.title}</span>
                        <span className="tiny muted">
                          {typeLabel(t, hit.type)}
                          {hit.at ? ` · ${formatDate(hit.at)}` : ''}
                        </span>
                        {hit.snippet && <span className="tiny muted lnk-hit-snippet">{hit.snippet}</span>}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
        {selected && (
          <div className="lnk-choice">
            <p className="small">
              <strong>{t('dialog.selected')}:</strong> {selected.title}
            </p>
            <div className="field-row">
              <Field label={t('dialog.relation')}>
                <Select value={relation} onChange={(e) => setRelation(e.target.value)} options={RELATIONS.map((r) => ({ value: r, label: relationLabel(t, r) }))} />
              </Field>
              <div className="field">
                <span className="field-label">{t('dialog.direction')}</span>
                <div className="seg" role="group" aria-label={t('dialog.direction')}>
                  <button type="button" aria-pressed={forward} onClick={() => setForward(true)}>
                    {t('dialog.forward')}
                  </button>
                  <button type="button" aria-pressed={!forward} onClick={() => setForward(false)}>
                    {t('dialog.backward')}
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
        {link.error && (
          <p className="field-error" role="alert">
            {linkErrorMessage(link.error, t)}
          </p>
        )}
      </form>
    </Dialog>
  )
}
