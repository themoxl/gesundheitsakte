/**
 * Folder tree of one person's documents (detail page, left column next to the viewer): folders by kind or by
 * year, client-side filter, current document marked. Uses the list page's query key, so both share the cache.
 * Preferences per device in localStorage `gesundheitsakte.documents.tree.v1` = {group, open, collapsed}.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { cx, EmptyState, Icon, IconButton, LoadingLine } from '@/core/ui'
import { DOCUMENT_KINDS, documentKeys, EMPTY_FILTERS, isProcessing, listQuery, type DocumentRead } from './api'

export type TreeGroup = 'kind' | 'year'

export interface TreePrefs {
  group: TreeGroup
  /** Tree column visible on the detail page */
  open: boolean
  /** Folder keys the user collapsed (`kind:<kind>`, `year:<yyyy>`, `year:none`) */
  collapsed: string[]
}

export const TREE_STORAGE_KEY = 'gesundheitsakte.documents.tree.v1'
const DEFAULT_PREFS: TreePrefs = { group: 'kind', open: true, collapsed: [] }
const MAX_COLLAPSED = 200

/** Stored preferences; unknown or broken values fall back to the defaults. */
export function readTreePrefs(): TreePrefs {
  try {
    const raw = window.localStorage.getItem(TREE_STORAGE_KEY)
    if (!raw) return { ...DEFAULT_PREFS }
    const data = JSON.parse(raw) as Record<string, unknown> | null
    if (!data || typeof data !== 'object') return { ...DEFAULT_PREFS }
    return {
      group: data.group === 'year' ? 'year' : 'kind',
      open: typeof data.open === 'boolean' ? data.open : DEFAULT_PREFS.open,
      collapsed: Array.isArray(data.collapsed)
        ? data.collapsed.filter((key): key is string => typeof key === 'string').slice(0, MAX_COLLAPSED)
        : [],
    }
  } catch {
    return { ...DEFAULT_PREFS }
  }
}

/** Merge `patch` into the stored preferences (silently ignored without storage: the choice lasts until reload). */
export function writeTreePrefs(patch: Partial<TreePrefs>): void {
  try {
    window.localStorage.setItem(TREE_STORAGE_KEY, JSON.stringify({ ...readTreePrefs(), ...patch }))
  } catch {
    /* no storage */
  }
}

interface Folder {
  key: string
  label: string
  docs: DocumentRead[]
}

const docDate = (doc: DocumentRead) => doc.documentDate ?? doc.createdAt ?? ''
const byDateDesc = (a: DocumentRead, b: DocumentRead) =>
  docDate(b).localeCompare(docDate(a)) || (b.createdAt ?? '').localeCompare(a.createdAt ?? '')

/** Same year rule as the list facets: document date, else upload date. */
function yearKey(doc: DocumentRead): string {
  const year = docDate(doc).slice(0, 4)
  return /^\d{4}$/.test(year) ? `year:${year}` : 'year:none'
}

export function folderKey(doc: DocumentRead, group: TreeGroup): string {
  return group === 'kind' ? `kind:${doc.kind}` : yearKey(doc)
}

/** Case- and accent-insensitive like the text search (highlight.ts). */
function normalize(value: string): string {
  return value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

export function DocumentTree({ personId, currentId, onCollapse }: { personId: string; currentId: string; onCollapse?: () => void }) {
  const { t } = useTranslation('documents')
  const [prefs, setPrefs] = useState(readTreePrefs)
  const [filter, setFilter] = useState('')
  const currentRef = useRef<HTMLAnchorElement>(null)

  const query = useQuery({
    queryKey: documentKeys.list(personId, { ...EMPTY_FILTERS, family: false }),
    queryFn: () => unwrap(api.GET('/api/v1/documents', { params: { query: listQuery(personId, EMPTY_FILTERS) } })),
    refetchInterval: (state) => (state.state.data?.items?.some(isProcessing) ? 2000 : false),
  })
  const docs = useMemo(() => (Array.isArray(query.data?.items) ? query.data.items : []), [query.data])
  const group = prefs.group

  const update = (patch: Partial<TreePrefs>) => {
    setPrefs((current) => ({ ...current, ...patch }))
    writeTreePrefs(patch)
  }

  const folders = useMemo<Folder[]>(() => {
    const terms = normalize(filter.trim())
    const visible = terms ? docs.filter((d) => normalize(`${d.title} ${d.originalFilename}`).includes(terms)) : docs
    const map = new Map<string, DocumentRead[]>()
    for (const doc of visible) {
      const key = folderKey(doc, group)
      map.set(key, [...(map.get(key) ?? []), doc])
    }
    let keys: string[]
    if (group === 'kind') {
      const known = DOCUMENT_KINDS.map((k) => `kind:${k}`)
      keys = [...known.filter((k) => map.has(k)), ...[...map.keys()].filter((k) => !known.includes(k))]
    } else {
      keys = [...map.keys()].sort((a, b) => (a === 'year:none' ? 1 : b === 'year:none' ? -1 : b.localeCompare(a)))
    }
    return keys.map((key) => {
      const value = key.slice(key.indexOf(':') + 1)
      const label =
        group === 'kind' ? t(`kinds.${value}`, { defaultValue: value }) : value === 'none' ? t('tree.noDate') : value
      return { key, label, docs: [...(map.get(key) ?? [])].sort(byDateDesc) }
    })
  }, [docs, filter, group, t])

  // The folder holding the current document opens whenever the current document (or the grouping) changes.
  const current = docs.find((d) => d.id === currentId)
  const currentFolder = current ? folderKey(current, group) : null
  useEffect(() => {
    if (!currentFolder) return
    setPrefs((p) => {
      if (!p.collapsed.includes(currentFolder)) return p
      const collapsed = p.collapsed.filter((k) => k !== currentFolder)
      writeTreePrefs({ collapsed })
      return { ...p, collapsed }
    })
  }, [currentId, currentFolder])

  useEffect(() => {
    currentRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [currentId, currentFolder])

  const toggle = (key: string) => {
    const collapsed = prefs.collapsed.includes(key) ? prefs.collapsed.filter((k) => k !== key) : [...prefs.collapsed, key]
    update({ collapsed: collapsed.slice(-MAX_COLLAPSED) })
  }
  const filtering = filter.trim() !== ''

  return (
    <nav className="doc-tree" aria-label={t('tree.title')}>
      <div className="doc-tree-head">
        <div className="doc-tree-title">
          <Icon name="folder" />
          <strong>{t('tree.title')}</strong>
          {query.data && <span className="doc-tree-count">{docs.length}</span>}
          {onCollapse && <IconButton icon="chevron-left" label={t('tree.hide')} className="small" onClick={onCollapse} />}
        </div>
        <label className="search">
          <Icon name="search" />
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t('tree.filter')} aria-label={t('tree.filter')} />
        </label>
        <div className="seg" role="group" aria-label={t('tree.groupBy')}>
          <button type="button" aria-pressed={group === 'kind'} onClick={() => update({ group: 'kind' })}>
            {t('tree.byKind')}
          </button>
          <button type="button" aria-pressed={group === 'year'} onClick={() => update({ group: 'year' })}>
            {t('tree.byYear')}
          </button>
        </div>
      </div>
      <div className="doc-tree-body">
        {query.isPending && <LoadingLine label={t('common:state.loading')} />}
        {query.error && <EmptyState compact error icon="alert" title={errorMessage(query.error, t)} />}
        {query.data && docs.length === 0 && <EmptyState compact icon="document" title={t('empty')} />}
        {query.data && docs.length > 0 && folders.length === 0 && <p className="muted small">{t('noResults')}</p>}
        {folders.length > 0 && (
          <ul className="doc-tree-list">
            {folders.map((folder) => {
              const open = filtering || !prefs.collapsed.includes(folder.key)
              return (
                <li key={folder.key}>
                  <button type="button" className="doc-tree-folder" aria-expanded={open} onClick={() => toggle(folder.key)}>
                    <Icon name={open ? 'chevron-down' : 'chevron-right'} />
                    <Icon name="folder" />
                    <span className="grow">{folder.label}</span>
                    <span className="doc-tree-count">{folder.docs.length}</span>
                  </button>
                  {open && (
                    <ul className="doc-tree-docs">
                      {folder.docs.map((doc) => {
                        const isCurrent = doc.id === currentId
                        const name = doc.title || doc.originalFilename
                        const date = doc.documentDate ? formatDate(doc.documentDate) : t('tree.uploaded', { date: formatDate(doc.createdAt) })
                        return (
                          <li key={doc.id}>
                            <Link
                              ref={isCurrent ? currentRef : undefined}
                              to={`/documents/${doc.id}`}
                              className={cx('doc-tree-item', isProcessing(doc) && 'is-processing')}
                              aria-current={isCurrent ? 'page' : undefined}
                              title={name}
                            >
                              <span className="doc-tree-name">{name}</span>
                              <span className="doc-tree-meta">
                                {group === 'year' ? `${date} · ${t(`kinds.${doc.kind}`, { defaultValue: doc.kind })}` : date}
                              </span>
                            </Link>
                          </li>
                        )
                      })}
                    </ul>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </nav>
  )
}
