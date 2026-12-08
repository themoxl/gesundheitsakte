/**
 * Top bar search with a live dropdown (top 8 hits grouped by module). Intended to replace the plain search
 * form in `src/core/layout/AppShell.tsx` (keeps the `.topbar-search` class, so `useSearchHotkey` finds it).
 *
 *   <TopbarSearch />            Ctrl/Cmd+K focuses it; ↑/↓ choose; Enter opens the hit or `/search?q=`; Esc closes
 */
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Icon } from '@/core/ui'
import { Highlight } from './Highlight'
import { groupHits, hitKey, hitsOf, queryTerms, useDebounced, useSearch, type SearchHit } from './api'
import { isSearchHotkey } from './useSearchHotkey'
import './search.css'

const MAX_HITS = 8

export interface TopbarSearchProps {
  /** Register Ctrl/Cmd+K for this input (default true) */
  hotkey?: boolean
  /** Restrict live hits to one person (default: all readable persons) */
  personId?: string | null
}

export function TopbarSearch({ hotkey = true, personId = null }: TopbarSearchProps) {
  const { t } = useTranslation('search')
  const navigate = useNavigate()
  const base = useId()
  const formRef = useRef<HTMLFormElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const [value, setValue] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const q = useDebounced(value.trim(), 250)
  const results = useSearch(q, personId, MAX_HITS)
  const hits = useMemo(() => hitsOf(results.data).slice(0, MAX_HITS), [results.data])
  const groups = useMemo(() => groupHits(hits), [hits])
  const ordered = groups.flatMap((g) => g.hits)
  const terms = useMemo(() => queryTerms(q), [q])
  const showDrop = open && value.trim().length >= 2
  // the last option is "all results"
  const optionCount = ordered.length + 1

  useEffect(() => setActive(-1), [q])

  useEffect(() => {
    if (!hotkey) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat || !isSearchHotkey(event)) return
      if ((event.target as HTMLElement | null)?.closest?.('[data-thea]')) return
      event.preventDefault()
      inputRef.current?.focus()
      inputRef.current?.select()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [hotkey])

  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => {
      if (!formRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  const close = () => {
    setOpen(false)
    setActive(-1)
  }
  const openHit = (hit: SearchHit) => {
    if (!hit.url) return
    close()
    setValue('')
    navigate(hit.url)
  }
  const openAll = () => {
    const query = value.trim()
    if (query.length < 2) return
    close()
    navigate(`/search?q=${encodeURIComponent(query)}`)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setOpen(true)
      setActive((i) => (i + 1) % optionCount)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setOpen(true)
      setActive((i) => (i <= 0 ? optionCount - 1 : i - 1))
    } else if (event.key === 'Escape') {
      if (showDrop) {
        event.preventDefault()
        event.stopPropagation()
        close()
      } else {
        inputRef.current?.blur()
      }
    } else if (event.key === 'Enter') {
      event.preventDefault()
      const hit = ordered[active]
      if (hit) openHit(hit)
      else openAll()
    }
  }
  const optionId = (index: number) => `${base}-opt-${index}`

  let index = -1
  return (
    <form ref={formRef} className="topbar-search srch-topbar" role="search" onSubmit={(event) => event.preventDefault()}>
      <label className="search">
        <Icon name="search" />
        <input
          ref={inputRef}
          value={value}
          onChange={(event) => {
            setValue(event.target.value)
            setOpen(true)
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          placeholder={t('topbar.label')}
          aria-label={t('topbar.label')}
          role="combobox"
          aria-expanded={showDrop}
          aria-controls={`${base}-list`}
          aria-activedescendant={showDrop && active >= 0 ? optionId(active) : undefined}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
        />
      </label>
      {showDrop && (
        <div className="srch-drop" id={`${base}-list`} role="listbox" aria-label={t('topbar.results')}>
          {results.isFetching && hits.length === 0 && <div className="srch-drop-empty">{t('searching')}</div>}
          {!results.isFetching && results.data && hits.length === 0 && (
            <div className="srch-drop-empty">{t('none', { q: value.trim() })}</div>
          )}
          {groups.map((group) => (
            <div key={group.module} role="group" aria-label={t(`modules.${group.module}`, { defaultValue: group.module })}>
              <div className="srch-drop-head">{t(`modules.${group.module}`, { defaultValue: group.module })}</div>
              {group.hits.map((hit) => {
                index += 1
                const position = index
                return (
                  <div
                    key={hitKey(hit)}
                    id={optionId(position)}
                    role="option"
                    aria-selected={active === position}
                    className="srch-drop-item"
                    onMouseDown={(event) => event.preventDefault()}
                    onMouseEnter={() => setActive(position)}
                    onClick={() => openHit(hit)}
                  >
                    <span>
                      <Highlight text={hit.title} terms={terms} />
                    </span>
                    {hit.snippet && (
                      <span className="srch-snippet">
                        <Highlight text={hit.snippet} terms={terms} />
                      </span>
                    )}
                  </div>
                )
              })}
            </div>
          ))}
          <div
            id={optionId(ordered.length)}
            role="option"
            aria-selected={active === ordered.length}
            className="srch-drop-item srch-drop-all"
            onMouseDown={(event) => event.preventDefault()}
            onMouseEnter={() => setActive(ordered.length)}
            onClick={openAll}
          >
            {t('showAll', { q: value.trim() })}
          </div>
        </div>
      )}
    </form>
  )
}
