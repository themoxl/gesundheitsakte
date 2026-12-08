/**
 * Viewer area sidebar (see `ImagingAreaNav`): study header, review progress and a compact series list.
 * Views: one-line rows with a tiny thumbnail or a two-column thumbnail grid; the list can be collapsed (the
 * quick switcher in the tool row stays). Roving focus: ↑/↓ (grid also ←/→), Pos1/Ende, Enter selects.
 */
import type { TFunction } from 'i18next'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { Icon } from '@/core/ui'
import type { Progress, Series, SeriesStatus, StudyDetail } from './api'
import { ToolIcon } from './ToolIcon'

export function seriesTag(series: Series, t: TFunction): string {
  return series.seriesNumber === null || series.seriesNumber === undefined ? t('series.tag') : t('series.tagNumber', { number: series.seriesNumber })
}

/** "Farbe (RGB)", "Farbe (Palette)", "Graustufen (MONOCHROME2)" - what kind of pixels a series has. */
export function photometricLabel(series: Pick<Series, 'photometric' | 'color'>, t: TFunction): string {
  const name = series.photometric ?? ''
  if (series.color) return t('color.label', { name: name === 'PALETTE COLOR' ? t('color.palette') : name || 'RGB' })
  return name ? t('color.gray', { name }) : t('color.grayPlain')
}

/** Short series label for compact places: "S 3 · T2 tra". */
export function seriesShort(series: Series, t: TFunction): string {
  const number = series.seriesNumber === null || series.seriesNumber === undefined ? '' : t('series.short', { number: series.seriesNumber })
  return [number, series.label].filter(Boolean).join(' · ')
}

type View = 'list' | 'grid'
interface Prefs {
  view: View
  collapsed: boolean
}
const PREFS_KEY = 'gesundheitsakte.imaging.series.v1'

function loadPrefs(): Prefs {
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) ?? '{}') as Partial<Prefs>
    return { view: raw.view === 'grid' ? 'grid' : 'list', collapsed: raw.collapsed === true }
  } catch {
    return { view: 'list', collapsed: false }
  }
}

function savePrefs(prefs: Prefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs))
  } catch {
    /* storage blocked: the choice lasts until reload */
  }
}

export function StatusMark({ status, label }: { status: SeriesStatus; label: string }) {
  return (
    <span className="img-status-mark" data-status={status} title={label}>
      <span className="sr-only">{label}</span>
    </span>
  )
}

export function SeriesList({
  study,
  selectedId,
  onSelect,
  progress = null,
  markCounts,
}: {
  study: StudyDetail
  selectedId: string | null
  onSelect: (id: string) => void
  progress?: Progress | null
  markCounts?: Map<string, number>
}) {
  const { t } = useTranslation('imaging')
  const [prefs, setPrefs] = useState<Prefs>(loadPrefs)
  const [focusId, setFocusId] = useState<string | null>(selectedId)
  const refs = useRef(new Map<string, HTMLButtonElement>())
  const statusById = new Map((progress?.series ?? []).map((s) => [s.seriesId, s]))
  const series = study.series
  const listId = `img-series-${study.id}`

  useEffect(() => setFocusId(selectedId), [selectedId])
  const update = (patch: Partial<Prefs>) =>
    setPrefs((current) => {
      const next = { ...current, ...patch }
      savePrefs(next)
      return next
    })

  const onKey = (event: KeyboardEvent<HTMLButtonElement>, position: number) => {
    const columns = prefs.view === 'grid' ? 2 : 1
    const moves: Record<string, number> = { ArrowDown: columns, ArrowUp: -columns }
    if (prefs.view === 'grid') Object.assign(moves, { ArrowRight: 1, ArrowLeft: -1 })
    let next: number | null = null
    if (event.key in moves) next = Math.max(0, Math.min(series.length - 1, position + moves[event.key]))
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = series.length - 1
    if (next === null) return
    event.preventDefault()
    event.stopPropagation() // the viewer's arrow keys scroll slices - not while moving through the list
    const target = series[next]
    setFocusId(target.id)
    refs.current.get(target.id)?.focus()
  }

  const current = series.find((s) => s.id === selectedId) ?? null
  const viewed = progress ? progress.seriesViewed : 0
  const total = progress ? progress.seriesTotal : series.length

  return (
    <div className="img-slot">
      <div className="img-study-head">
        <strong className="img-study-title" title={study.label}>
          {study.label}
        </strong>
        <span className="muted tiny">
          {[study.modalities.join(' / '), study.studyDate ? formatDate(study.studyDate) : null].filter(Boolean).join(' · ')}
        </span>
      </div>
      {progress && total > 0 ? (
        <div className="img-slot-progress">
          <progress max={total} value={viewed} aria-label={t('progress.barLabel')} />
          <span className="tiny muted num">{t('progress.seriesShort', { viewed, total })}</span>
        </div>
      ) : null}
      <div className="img-series-bar">
        <button
          type="button"
          className="img-series-toggle eyebrow"
          aria-expanded={!prefs.collapsed}
          aria-controls={listId}
          onClick={() => update({ collapsed: !prefs.collapsed })}
        >
          <Icon name={prefs.collapsed ? 'chevron-right' : 'chevron-down'} />
          {t('series.title')} <span className="muted">{series.length}</span>
        </button>
        <span className="spacer" />
        <div className="img-view-switch" role="group" aria-label={t('series.view')}>
          {(['list', 'grid'] as const).map((view) => (
            <button
              key={view}
              type="button"
              className="icon-btn small"
              aria-pressed={prefs.view === view}
              aria-label={t(`series.views.${view}`)}
              title={t(`series.views.${view}`)}
              onClick={() => update({ view, collapsed: false })}
            >
              <ToolIcon name={view} />
            </button>
          ))}
        </div>
      </div>
      {series.length === 0 ? <p className="muted small">{t('series.none')}</p> : null}
      {prefs.collapsed ? (
        current ? (
          <p className="img-series-current small" id={listId}>
            {seriesShort(current, t)}
          </p>
        ) : null
      ) : (
        <ul className="img-series-list" id={listId} data-view={prefs.view} aria-label={t('series.title')}>
          {series.map((item, position) => {
            const state = statusById.get(item.id)
            const status: SeriesStatus = state?.status ?? 'unseen'
            const statusLabel = t(`progress.status.${status}`)
            const marks = markCounts?.get(item.id) ?? 0
            const meta = [
              seriesTag(item, t),
              t('series.images', { count: item.frameCount }),
              item.orientation ? t(`orientation.${item.orientation}`) : '',
              item.color ? photometricLabel(item, t) : '',
            ]
              .filter(Boolean)
              .join(' · ')
            return (
              <li key={item.id}>
                <button
                  ref={(el) => {
                    if (el) refs.current.set(item.id, el)
                    else refs.current.delete(item.id)
                  }}
                  type="button"
                  className="img-series-item"
                  aria-current={item.id === selectedId ? 'true' : undefined}
                  tabIndex={item.id === (focusId ?? selectedId ?? series[0]?.id) ? 0 : -1}
                  title={`${item.label} · ${meta} · ${statusLabel}${state && status === 'viewed' ? ` (${state.viewedCount}/${state.frameCount})` : ''}`}
                  onClick={() => onSelect(item.id)}
                  onFocus={() => setFocusId(item.id)}
                  onKeyDown={(e) => onKey(e, position)}
                >
                  <img className="img-thumb" src={item.thumbnailUrl} alt="" loading="lazy" decoding="async" />
                  <span className="img-series-name">{item.label}</span>
                  <span className="img-series-meta tiny muted num">
                    {item.seriesNumber !== null && item.seriesNumber !== undefined ? t('series.short', { number: item.seriesNumber }) : ''}
                    <span className="sr-only">{` · ${t('series.images', { count: item.frameCount })}`}</span>
                    <span aria-hidden="true">{` · ${item.frameCount}`}</span>
                    {marks ? <span className="img-series-marks" title={t('marks.countTitle', { count: marks })}>{` ★${marks}`}</span> : null}
                    {item.color ? <span className="img-series-color">{` · ${t('series.colorShort')}`}</span> : null}
                  </span>
                  <StatusMark status={status} label={statusLabel} />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
