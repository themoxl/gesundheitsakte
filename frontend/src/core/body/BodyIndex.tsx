/**
 * The index of the body page: every region with its areas, every organ system and the entries without a body
 * assignment, as rows that select in place. It is the area navigation of the body page in the left sidebar
 * (`BodyAreaNav`, registered in `module.ts`; docs/design.md §1: choose on the left, work in the middle). Where
 * that navigation is not in sight, the page shows the same index as one collapsed section below the figure.
 */
import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { DRAWER_BREAKPOINT, useLayout } from '@/core/layout/LayoutProvider'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { cx, Icon } from '@/core/ui'
import { useBodyOverview, type BodyOverview, type BodyRegion } from './api'
import { BodyCounts } from './BodyCounts'
import { layerFor } from './figure/zones'
import { bodyPageLink, readBodyPageState, UNASSIGNED_BODY_AREA, type BodyPageState } from './links'

/** Open from the start: its areas (ears, nose, teeth) have no place of their own on the figure of the whole body. */
const HEAD_REGION = 'head_neck'
/** Carried by every link of the index, so the page can bring the figure back into view. */
export const FROM_BODY_INDEX = { bodyIndex: true } as const

interface IndexLinks {
  /** Address that selects an area, a region or an area group (with its members) in place. */
  area: (id: string, members?: readonly string[]) => string
  system: (id: string) => string
}

/** The addresses of the rows: the selection changes, everything else of the page's state stays. */
function indexLinks(state: BodyPageState): IndexLinks {
  const kept = { ...state, area: undefined, side: undefined, system: undefined, only: undefined }
  return {
    // An area is shown in the layer that draws it as a part of its own (an ear on the head plate stays there).
    area: (id, members = []) => bodyPageLink({ ...kept, layer: layerFor(id, state.layer ?? 'outer', members), area: id }),
    system: (id) => bodyPageLink({ ...kept, system: id }),
  }
}

export interface BodyIndexProps {
  overview: BodyOverview
  /** What the page shows (from its address): marks the selected row and is kept by the links. */
  state: BodyPageState
  /** A row was chosen. */
  onChoose?: () => void
  /** Keep the selected row in view while the index is in sight (the sidebar; not the section on the page). */
  follow?: boolean
}

interface RowProps {
  to: string
  label: string
  count: number
  /** Lab values and vital signs: a row with those is not empty. */
  measurements: number
  current: boolean
  /** An area beneath its region. */
  sub?: boolean
  /** A row without a toggle in front of it: its label starts where the labels of the regions start. */
  plain?: boolean
  /** An area group: it stands for several of the rows below it. */
  group?: boolean
  onChoose?: () => void
}

function Row({ to, label, count, measurements, current, sub = false, plain = false, group = false, onChoose }: RowProps) {
  return (
    <Link
      className={cx('nav-item', 'body-nav-item', current && 'active', sub && 'body-nav-sub', plain && 'body-nav-plain', group && 'body-nav-group')}
      to={to}
      state={FROM_BODY_INDEX}
      aria-current={current ? 'true' : undefined}
      data-empty={(count === 0 && measurements === 0) || undefined}
      onClick={onChoose}
    >
      <span className="nav-label">{label}</span>
      <BodyCounts className="nav-count" count={count} measurements={measurements} />
    </Link>
  )
}

interface RegionProps {
  region: BodyRegion
  area: string | undefined
  links: IndexLinks
  onChoose?: () => void
}

function Region({ region, area, links, onChoose }: RegionProps) {
  const { t } = useTranslation('body')
  const listId = useId()
  const areas = region.areas.filter((item) => item.id !== region.id)
  const groups = region.groups ?? []
  const holdsSelection = area !== undefined && (area === region.id || areas.some((item) => item.id === area) || groups.some((group) => group.id === area))
  const [open, setOpen] = useState(holdsSelection || region.id === HEAD_REGION)
  // A selection inside the region opens it, also when the person had closed it before.
  useEffect(() => {
    if (holdsSelection) setOpen(true)
  }, [holdsSelection, area])

  return (
    <li>
      <div className="body-nav-row">
        {areas.length > 0 ? (
          <button
            type="button"
            className="body-nav-toggle"
            aria-expanded={open}
            aria-controls={listId}
            aria-label={t('overview.toggle', { label: region.label })}
            title={t('overview.toggle', { label: region.label })}
            onClick={() => setOpen(!open)}
          >
            <Icon name="chevron-right" />
          </button>
        ) : null}
        <Row plain={areas.length === 0} to={links.area(region.id)} label={region.label} count={region.count} measurements={region.measurements ?? 0} current={area === region.id} onChoose={onChoose} />
      </div>
      {areas.length > 0 && (
        <ul id={listId} className="nav body-nav-list" hidden={!open}>
          {/* An area group ("HNO") comes before the single areas it spans. */}
          {groups.map((group) => (
            <li key={group.id}>
              <Row sub group to={links.area(group.id, group.members)} label={group.label} count={group.count} measurements={group.measurements ?? 0} current={area === group.id} onChoose={onChoose} />
            </li>
          ))}
          {areas.map((item) => (
            <li key={item.id}>
              <Row sub to={links.area(item.id)} label={item.label} count={item.count} measurements={item.measurements ?? 0} current={area === item.id} onChoose={onChoose} />
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

export function BodyIndex({ overview, state, onChoose, follow = false }: BodyIndexProps) {
  const { t } = useTranslation('body')
  const id = useId()
  const ref = useRef<HTMLElement>(null)
  const inSight = useRef(false)
  const links = indexLinks(state)
  const area = state.system ? undefined : state.area

  // While the person can see the index in the sidebar, the selected row stays in view (a tap on the figure may
  // select a row further down). An index that is scrolled away is left alone.
  useEffect(() => {
    const nav = ref.current
    if (!follow || !nav || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(([entry]) => {
      inSight.current = entry.isIntersecting
    })
    observer.observe(nav)
    return () => {
      observer.disconnect()
      inSight.current = false
    }
  }, [follow])
  useEffect(() => {
    if (!inSight.current) return
    // After the region of the selection has opened.
    const frame = requestAnimationFrame(() => ref.current?.querySelector('[aria-current="true"]')?.scrollIntoView?.({ block: 'nearest' }))
    return () => cancelAnimationFrame(frame)
  }, [area, state.system])

  return (
    <nav ref={ref} className="body-nav" aria-label={t('index.label')}>
      <div className="nav-section" id={`${id}-regions`}>
        {t('view.regions')}
      </div>
      <ul className="nav body-nav-list" aria-labelledby={`${id}-regions`}>
        {overview.regions.map((region) => (
          <Region key={region.id} region={region} area={area} links={links} onChoose={onChoose} />
        ))}
      </ul>
      <div className="nav-section" id={`${id}-systems`}>
        {t('view.systems')}
      </div>
      <ul className="nav body-nav-list" aria-labelledby={`${id}-systems`}>
        {overview.systems.map((item) => (
          <li key={item.id}>
            <Row plain to={links.system(item.id)} label={item.label} count={item.count} measurements={item.measurements ?? 0} current={state.system === item.id} onChoose={onChoose} />
          </li>
        ))}
      </ul>
      <ul className="nav body-nav-list body-nav-rest">
        <li>
          <Row plain to={links.area(UNASSIGNED_BODY_AREA)} label={t('overview.unassigned')} count={overview.unassigned} measurements={0} current={area === UNASSIGNED_BODY_AREA} onChoose={onChoose} />
        </li>
      </ul>
    </nav>
  )
}

/**
 * The index as the area navigation of the left sidebar. The shell renders it in place of the main navigation
 * while the person is on the body page; it reads the page's state from the address like the page itself.
 */
export default function BodyAreaNav({ onNavigate }: { onNavigate: () => void }) {
  const { t } = useTranslation('body')
  const { personId } = useActivePerson()
  const layout = useLayout()
  const [query] = useSearchParams()
  const overview = useBodyOverview(personId)
  // As an icon rail the sidebar has no room for names: one entry that opens it again.
  if (layout.left === 'mini' && layout.workspaceWidth > DRAWER_BREAKPOINT) {
    return (
      <nav className="nav" aria-label={t('index.label')}>
        <button type="button" className="nav-item" title={t('index.open')} aria-label={t('index.open')} onClick={() => layout.setLeft('full')}>
          <Icon name="body" />
          <span className="nav-label">{t('index.label')}</span>
        </button>
      </nav>
    )
  }
  if (!overview.data) return null
  return <BodyIndex overview={overview.data} state={readBodyPageState(query)} onChoose={onNavigate} follow />
}
