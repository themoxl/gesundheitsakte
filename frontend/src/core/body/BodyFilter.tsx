/**
 * The body as a filter for the list of a module (diagnoses, examinations, imaging studies, documents).
 *
 *   const body = useBodyFilter('condition', personId)
 *   <BodyFilter filter={body} />                           // in the toolbar: button, popover with the figure, chip
 *   rows.filter((row) => body.matches(row.id))             // narrows the rows the page already has
 *   <Table empty={body.empty ?? <EmptyState … />} />       // says so when the filter leaves nothing
 *
 * The filter lives in the page's address (`?body=knee&side=right`). On a phone or a touch screen the figure
 * opens as a dialog with one large view and a front/back switch, so every body part can be hit with a finger;
 * with a mouse it is a popover with both views. The figure is marked only
 * where this kind of record has entries. A body part of the figure stands for everything in it (the head with
 * brain, eyes, ears …); organs and other areas without a place of their own on the figure are offered below it.
 */
import { useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { Button, Dialog, EmptyState, Icon, LoadingLine, Popover } from '@/core/ui'
import { useBodyOverview, useBodyRefs, type BodyOverview, type BodyRefType } from './api'
import { Figure } from './figure/BodyFigure'
import type { ViewId } from './figure/geometry'
import { readOverview, ZONES, type FigureData, type PersonSide, type Target, type Zone } from './figure/zones'
import './body.css'

/** Parameters of the filter in the address of a list page. */
const AREA_PARAM = 'body'
const SIDE_PARAM = 'side'
/** The filter figure is the body surface: one part per area the person can point at. */
const LAYER = 'outer'
const OUTER_AREAS = new Set([...ZONES.front[LAYER], ...ZONES.back[LAYER]].map((zone) => zone.area))

export interface BodyFilterValue {
  /** A catalogue area or region. */
  area: string
  side?: PersonSide
}

export interface BodyFilterState {
  refType: BodyRefType
  /** The filter of the address, `null` without one. */
  value: BodyFilterValue | null
  /** Its name with the side ("Knie · rechts"); the raw ID until the catalogue is loaded. */
  label: string | null
  /** The filter is set and the matching records are not known yet. */
  pending: boolean
  /** IDs of the matching records, `null` without a filter and while they load. */
  ids: ReadonlySet<string> | null
  /** Whether a row belongs in the list. Without a filter, and while the IDs load, every row does. */
  matches: (id: string) => boolean
  set: (value: BodyFilterValue | null) => void
  /** The query string that keeps the filter, for pages that build addresses themselves (`?body=knee&side=right`). */
  search: string
  /** What to show when the filter leaves no row; `null` without a filter. */
  empty: ReactNode | null
  /** For the popover: this kind of record per body part. Loaded once the popover or a filter needs it. */
  overview: { data?: BodyOverview; error: unknown }
  data: FigureData | null
  target: Target | null
  /** The popover was opened: load what it shows. */
  prepare: () => void
}

/** Reads the filter from the address, loads the matching IDs and offers everything a list page needs. */
export function useBodyFilter(refType: BodyRefType, personId: string | null): BodyFilterState {
  const { t } = useTranslation('body')
  const [params, setParams] = useSearchParams()
  const area = params.get(AREA_PARAM) || null
  const rawSide = params.get(SIDE_PARAM)
  const side = rawSide === 'left' || rawSide === 'right' ? rawSide : undefined
  const value = useMemo<BodyFilterValue | null>(() => (area ? { area, side } : null), [area, side])

  // A list that is never filtered by body part asks the server nothing.
  const [prepared, setPrepared] = useState(false)
  const overview = useBodyOverview(personId, prepared || value !== null, refType)
  const data = useMemo(() => (Array.isArray(overview.data?.regions) ? readOverview(overview.data) : null), [overview.data])
  // What the selection stands for: a part of the figure with all of its areas, a region, or a single area.
  const target = useMemo(() => (data && value ? data.resolve(value, LAYER) : null), [data, value])
  const refs = useBodyRefs(personId, refType, target?.filter ?? null)
  // An ID the catalogue does not know (an old link) filters nothing away.
  const unknown = value !== null && data !== null && target === null
  const ids = value && !unknown && refs.data && !refs.isPlaceholderData ? refs.data : null
  const shown = value && !unknown ? (refs.data ?? null) : null
  const pending = value !== null && !unknown && ids === null && !refs.error

  return useMemo(() => {
    const set = (next: BodyFilterValue | null) =>
      setParams((current) => {
        const query = new URLSearchParams(current)
        query.delete(AREA_PARAM)
        query.delete(SIDE_PARAM)
        if (next) {
          query.set(AREA_PARAM, next.area)
          if (next.side) query.set(SIDE_PARAM, next.side)
        }
        return query
      })
    const name = target?.label ?? value?.area ?? null
    const label = name && target?.side ? `${name} · ${t(`figure.side.${target.side}`)}` : name
    const search = value ? `?${new URLSearchParams({ [AREA_PARAM]: value.area, ...(value.side ? { [SIDE_PARAM]: value.side } : {}) })}` : ''
    return {
      refType,
      value,
      label,
      pending,
      ids,
      // While another body part loads, the rows of the one before stay; a first load shows all rows.
      matches: (id: string) => shown === null || shown.has(id),
      set,
      search,
      empty: value && !unknown ? (
        <EmptyState
          compact
          icon="filter"
          title={t('filter.emptyFor', { label })}
          action={
            <Button size="small" icon="x" onClick={() => set(null)}>
              {t('filter.clear')}
            </Button>
          }
        />
      ) : null,
      overview,
      data,
      target,
      prepare: () => setPrepared(true),
    }
  }, [refType, value, target, pending, ids, shown, unknown, overview, data, setParams, t])
}

interface PickerProps {
  filter: BodyFilterState
  onPick: (value: BodyFilterValue | null) => void
  /** One large view with a front/back switch (phone, touch) instead of both views side by side. */
  single: boolean
}

const VIEWS: ViewId[] = ['front', 'back']
/** Small or touch screens get the figure as a dialog: a popover under the button leaves it no room. */
const needsSheet = () => typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 720px), (pointer: coarse)').matches

/** The content of the popover: the figure from the front and from behind, and the areas it does not draw. */
function Picker({ filter, onPick, single }: PickerProps) {
  const { t } = useTranslation('body')
  // Opens on the view that shows the chosen part.
  const [view, setView] = useState<ViewId>(() => (filter.target && !filter.target.zones.some((zone) => zone.view === 'front') ? 'back' : 'front'))
  const [hovered, setHovered] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const { data, overview, value, target } = filter
  const selected = useMemo(() => (target?.zones ?? []).map((zone) => zone.id), [target])
  // Areas with entries that are not a part of the figure themselves (organs, parts of the head, whole regions).
  const parts = useMemo(() => {
    const rows: Array<{ id: string; label: string; count: number }> = []
    for (const region of overview.data?.regions ?? []) {
      for (const area of region.areas) {
        if (OUTER_AREAS.has(area.id)) continue
        const count = area.id === region.id ? (area.direct ?? 0) : area.count
        if (count > 0) rows.push({ id: area.id, label: area.label, count: area.id === region.id ? region.count : area.count })
      }
    }
    return rows
  }, [overview.data])

  if (overview.error) return <p className="body-filter-note" role="alert">{errorMessage(overview.error, t, 'body')}</p>
  if (!data || !overview.data) return <LoadingLine label={t('common:state.loading')} />
  const assigned = overview.data.total - overview.data.unassigned
  const pick = (zone: Zone) => {
    const again = value?.area === zone.area && (value.side ?? null) === zone.side
    onPick(again ? null : { area: zone.area, side: zone.side ?? undefined })
  }
  return (
    <>
      <p className="body-filter-note">{assigned > 0 ? t('filter.hint') : t('filter.nothing')}</p>
      {single && (
        <div className="seg body-filter-views" role="group" aria-label={t('figure.view.label')}>
          {VIEWS.map((id) => (
            <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}>
              {t(`figure.view.${id}`)}
            </button>
          ))}
        </div>
      )}
      <div className="body-figure body-filter-figure" data-layer={LAYER} data-single={single || undefined}>
        <div className="body-figure-stage">
          {(single ? [view] : VIEWS).map((id) => (
            <Figure key={id} view={id} layer={LAYER} data={data} selected={selected} hovered={hovered} focused={focused} onSelect={pick} onHover={setHovered} onFocus={setFocused} />
          ))}
        </div>
      </div>
      {parts.length > 0 && (
        <div className="body-filter-parts" role="group" aria-label={t('filter.parts')}>
          <span className="body-filter-parts-title" aria-hidden="true">{t('filter.parts')}</span>
          {parts.map((part) => (
            <button key={part.id} type="button" className="body-chip" aria-pressed={value?.area === part.id} onClick={() => onPick(value?.area === part.id ? null : { area: part.id })}>
              {part.label}
              <span className="body-count">
                <span aria-hidden="true">{part.count}</span>
                <span className="sr-only">{t('overview.count', { count: part.count })}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  )
}

/** Button, popover and chip for the toolbar of a list page. */
export function BodyFilter({ filter }: { filter: BodyFilterState }) {
  const { t } = useTranslation('body')
  const anchor = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [sheet, setSheet] = useState(false)
  const [place, setPlace] = useState<{ align: 'start' | 'end'; top: number }>({ align: 'start', top: 0 })

  const toggle = () => {
    const rect = anchor.current?.getBoundingClientRect()
    // 21rem wide at most: opened to the left where it would leave the window on the right.
    if (rect) setPlace({ align: rect.left + 340 > window.innerWidth - 8 && rect.right > window.innerWidth / 2 ? 'end' : 'start', top: rect.bottom + 4 })
    filter.prepare()
    setSheet(needsSheet())
    setOpen(!open)
  }
  const pick = (value: BodyFilterValue | null) => {
    filter.set(value)
    setOpen(false)
    anchor.current?.focus()
  }

  return (
    <div className="body-filter" role="group" aria-label={t('filter.title')}>
      <button ref={anchor} type="button" className="btn small" aria-haspopup="dialog" aria-expanded={open} onClick={toggle}>
        <Icon name="body" />
        {t('filter.button')}
      </button>
      {filter.value && (
        <span className="body-filter-chip">
          <span>{filter.label}</span>
          <button type="button" aria-label={t('filter.remove', { label: filter.label })} title={t('filter.clear')} onClick={() => filter.set(null)}>
            <Icon name="x" />
          </button>
        </span>
      )}
      {filter.pending && (
        <span className="body-filter-loading" role="status">
          {t('filter.loading')}
        </span>
      )}
      {sheet ? (
        <Dialog open={open} title={t('filter.title')} onClose={() => setOpen(false)}>
          <div className="body-filter-pop body-filter-sheet">
            <Picker filter={filter} onPick={pick} single />
          </div>
        </Dialog>
      ) : (
        <Popover anchor={anchor} open={open} onClose={() => setOpen(false)} align={place.align} role="dialog" label={t('filter.title')}>
          <div className="body-filter-pop" style={{ '--body-filter-top': `${place.top}px` } as CSSProperties}>
            <Picker filter={filter} onPick={pick} single={false} />
          </div>
        </Popover>
      )}
    </div>
  )
}
