/**
 * Full search page (`/search?q=`): live search while typing (debounced, URL kept in sync), results grouped by
 * module, person scope, module filter chips, query words highlighted, ↑/↓ + Enter to open a hit.
 * Backend: FTS5 over document text and notes plus every module's SearchProvider (GET /api/v1/search).
 */
import { useMutation } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatDate } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, EmptyState, Icon, LoadingLine, PersonBadge, StatusChip, useToast } from '@/core/ui'
import { Highlight } from './Highlight'
import { groupHits, hitKey, hitsOf, queryTerms, useDebounced, useSearch, type SearchHit } from './api'
import './search.css'

export default function SearchPage() {
  const { t } = useTranslation('search')
  const toast = useToast()
  const navigate = useNavigate()
  const { isAdmin } = useAuth()
  const [params, setParams] = useSearchParams()
  const urlQuery = (params.get('q') ?? '').trim()
  const [input, setInput] = useState(urlQuery)
  const [onlyPerson, setOnlyPerson] = useState(false)
  const [hiddenModules, setHiddenModules] = useState<Set<string>>(new Set())
  const [active, setActive] = useState(-1)
  const { person, persons } = useActivePerson()
  const scopeId = onlyPerson && person ? person.id : null
  const debounced = useDebounced(input.trim(), 300)

  // keep the URL in sync with what is typed (debounced); back/forward updates the input
  useEffect(() => {
    if (debounced !== urlQuery) setParams(debounced ? { q: debounced } : {}, { replace: true })
  }, [debounced]) // eslint-disable-line react-hooks/exhaustive-deps -- only when the debounced input changes
  useEffect(() => {
    if (urlQuery !== debounced) setInput(urlQuery)
  }, [urlQuery]) // eslint-disable-line react-hooks/exhaustive-deps -- only on external URL changes

  const results = useSearch(urlQuery, scopeId)
  const hits = useMemo(() => hitsOf(results.data), [results.data])
  const groups = useMemo(() => groupHits(hits), [hits])
  const visibleGroups = groups.filter((g) => !hiddenModules.has(g.module))
  const visible = visibleGroups.flatMap((g) => g.hits)
  const terms = useMemo(() => queryTerms(urlQuery), [urlQuery])
  const activeHit: SearchHit | undefined = visible[active]

  useEffect(() => setActive(-1), [urlQuery, scopeId, hiddenModules])

  useTheaContext({
    module: 'search',
    screen: 'list',
    personId: scopeId,
    viewText: urlQuery ? `${t('title')} › „${urlQuery}“` : t('title'),
  })

  const reindex = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/search/reindex')),
    onSuccess: (result) => toast(t('reindexed', { documents: result?.documents ?? 0, notes: result?.notes ?? 0 })),
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })

  const moduleLabel = (module: string) => t(`modules.${module}`, { defaultValue: module })
  const personOf = (id: string | null) => (id ? persons.find((p) => p.id === id) : undefined)
  const toggleModule = (module: string) =>
    setHiddenModules((set) => {
      const next = new Set(set)
      if (next.has(module)) next.delete(module)
      else next.add(module)
      return next
    })

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' && visible.length) {
      event.preventDefault()
      setActive((i) => (i + 1) % visible.length)
    } else if (event.key === 'ArrowUp' && visible.length) {
      event.preventDefault()
      setActive((i) => (i <= 0 ? visible.length - 1 : i - 1))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      if (activeHit?.url) navigate(activeHit.url)
      else if (input.trim().length >= 2) setParams({ q: input.trim() }, { replace: true })
    } else if (event.key === 'Escape' && active >= 0) {
      setActive(-1)
    }
  }

  const optionId = (hit: SearchHit) => `srch-${hitKey(hit).replace(/[^a-zA-Z0-9_-]/g, '-')}`

  return (
    <Page
      title={t('title')}
      actions={
        isAdmin && (
          <Button variant="ghost" size="small" icon="refresh" busy={reindex.isPending} onClick={() => reindex.mutate()}>
            {t('reindex')}
          </Button>
        )
      }
    >
      <form className="srch-form" role="search" onSubmit={(event) => event.preventDefault()}>
        <label className="srch-input-wrap">
          <Icon name="search" />
          <input
            className="srch-input"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t('placeholder')}
            aria-label={t('placeholder')}
            role="combobox"
            aria-expanded={visible.length > 0}
            aria-controls="srch-results"
            aria-activedescendant={activeHit ? optionId(activeHit) : undefined}
            aria-autocomplete="list"
            autoComplete="off"
            spellCheck={false}
            autoFocus
          />
        </label>
        <div className="srch-filters">
          <div className="srch-chips" role="group" aria-label={t('filter')}>
            {groups.length > 1 && (
              <StatusChip tone="all" pressed={hiddenModules.size === 0} count={hits.length} onClick={() => setHiddenModules(new Set())}>
                {t('allModules')}
              </StatusChip>
            )}
            {groups.length > 1 &&
              groups.map((g) => (
                <StatusChip key={g.module} pressed={!hiddenModules.has(g.module)} count={g.hits.length} onClick={() => toggleModule(g.module)}>
                  {moduleLabel(g.module)}
                </StatusChip>
              ))}
          </div>
          {person && (
            <div className="seg" role="group" aria-label={t('scope.label')}>
              <button type="button" aria-pressed={!onlyPerson} onClick={() => setOnlyPerson(false)}>
                {t('scope.all')}
              </button>
              <button type="button" aria-pressed={onlyPerson} onClick={() => setOnlyPerson(true)}>
                {person.displayName}
              </button>
            </div>
          )}
        </div>
      </form>

      {urlQuery.length < 2 && <EmptyState compact icon="search" title={t('hint')} text={t('keyboardHint')} />}
      {results.isFetching && urlQuery.length >= 2 && <LoadingLine label={t('searching')} />}
      {results.error && <EmptyState compact error icon="alert" title={errorMessage(results.error, t)} />}
      {results.data && urlQuery.length >= 2 && hits.length === 0 && !results.isFetching && (
        <EmptyState compact icon="search" title={t('none', { q: urlQuery })} />
      )}
      {urlQuery.length >= 2 && visible.length > 0 && (
        <div id="srch-results" role="listbox" aria-label={t('results', { count: visible.length })}>
          <p className="srch-meta" aria-live="polite">
            {t('results', { count: visible.length })}
          </p>
          {visibleGroups.map((group) => (
            <section key={group.module} className="srch-group" aria-label={moduleLabel(group.module)}>
              <h2 className="srch-group-head">
                {moduleLabel(group.module)} <span className="count">{group.hits.length}</span>
              </h2>
              <ul className="srch-list" role="presentation">
                {group.hits.map((hit) => {
                  const hitPerson = personOf(hit.personId)
                  const selected = activeHit !== undefined && hitKey(activeHit) === hitKey(hit)
                  return (
                    <li key={hitKey(hit)} id={optionId(hit)} role="option" aria-selected={selected} className="srch-hit">
                      <div className="srch-hit-main">
                        {hit.url ? (
                          <Link to={hit.url}>
                            <Highlight text={hit.title} terms={terms} />
                          </Link>
                        ) : (
                          <strong>
                            <Highlight text={hit.title} terms={terms} />
                          </strong>
                        )}
                        {hit.snippet && (
                          <p className="srch-snippet">
                            <Highlight text={hit.snippet} terms={terms} />
                          </p>
                        )}
                      </div>
                      <div className="srch-hit-side">
                        {hitPerson && <PersonBadge name={hitPerson.displayName} color={hitPerson.color} />}
                        <Badge tone="neutral">{moduleLabel(hit.module)}</Badge>
                        {hit.at && <span className="tiny muted">{formatDate(hit.at)}</span>}
                      </div>
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
      )}
    </Page>
  )
}
