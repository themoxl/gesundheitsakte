/**
 * Body page: the record by body part. The figure and the entries panel beside it are the page; the index of
 * all areas is the area navigation in the left sidebar (`BodyIndex.tsx`, registered in `module.ts`) and, where
 * that is not in sight, one collapsed section below the figure.
 * Whatever is selected (on the figure or in the index) shows its entries right here, an entry opens in the
 * right context sidebar, and the selection lives in the address (`/body?layer=head&area=ear&side=left`).
 */
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { DRAWER_BREAKPOINT, OVERLAY_BREAKPOINT, useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { bodyActionsFor } from '@/core/registry'
import { TimelineDetails, TimelineNotes, TimelineSource } from '@/core/timeline/TimelineContext'
import { EmptyState, Icon, LoadingLine } from '@/core/ui'
import { useBodyEntries, useBodyMeasurements, useBodyOverview, type BodyEntry, type BodyOverview } from './api'
import { BodyEntries, BodyHint } from './BodyEntries'
import { BodyIndex } from './BodyIndex'
import { measurementCount } from './BodyMeasurements'
import { BodyFigure } from './figure/BodyFigure'
import { bringToTop } from './figure/scroll'
import { readOverview, type Layer, type Zone } from './figure/zones'
import { bodyPageLink, bodyTimelineLink, readBodyPageState, type BodyPageState } from './links'
import './body.css'

const HEAD_REGION = 'head_neck'
const NOTHING_SELECTED = { area: undefined, side: undefined, system: undefined, only: undefined } as const

interface WorkspaceProps {
  overview: BodyOverview
  state: BodyPageState
  person: Person | null
  personId: string
}

function BodyWorkspace({ overview, state, person, personId }: WorkspaceProps) {
  const { t } = useTranslation('body')
  const navigate = useNavigate()
  const location = useLocation()
  const layout = useLayout()
  // The shell tells a page with an area navigation whether that navigation is open.
  const areaNav = useOutletContext<{ areaExpanded?: boolean } | null>()
  const indexId = useId()
  const [indexOpen, setIndexOpen] = useState(false)
  const figureRef = useRef<HTMLDivElement>(null)
  const data = useMemo(() => readOverview(overview), [overview])
  const layer: Layer = state.layer ?? 'outer'
  const view = state.figure ?? 'front'
  // The index is the area navigation of the left sidebar. It is in sight only while that sidebar is docked at
  // full width and shows the area (not the main navigation); as a drawer (phone), as the icon rail or hidden it
  // is not, and the page keeps a way to the index.
  const indexInSidebar = layout.workspaceWidth > DRAWER_BREAKPOINT && areaNav?.areaExpanded === true

  const target = useMemo(
    () => data.resolve({ area: state.area, side: state.side, system: state.system }, layer),
    [data, state.area, state.side, state.system, layer],
  )
  const part = target?.parts.find((item) => item.id === state.only && item.filter) ?? null
  // What the modules offer to record here ("Hörtest erfassen" at the ear): only for exactly that part (also as
  // the chosen chip of a bundle) or a group of parts such as HNO; not for the whole head or an organ system.
  const actions = useMemo(() => {
    if (!target || !person?.canWrite) return []
    const single = (target.kind === 'area' || target.kind === 'zone') && target.filter.area && !target.filter.area.includes(',')
    const areas = part ? [part.id] : target.kind === 'group' ? target.parts.map((item) => item.id) : single ? [target.filter.area!] : []
    return bodyActionsFor(areas)
  }, [target, part, person?.canWrite])
  const filter = target ? (part?.filter ?? target.filter) : null
  const filterKey = JSON.stringify(filter)
  const entries = useBodyEntries(personId, filter)
  const measurements = useBodyMeasurements(personId, filter)
  const [entryId, setEntryId] = useState<string | null>(null)
  const entry = entries.data?.find((item) => item.id === entryId) ?? null
  // Another body part, another list: the entry that was open belongs to the old one.
  useEffect(() => setEntryId(null), [filterKey, personId])

  // A row of the index selects in place; bring the figure and its panel back into view.
  const fromIndex = (location.state as { bodyIndex?: boolean } | null)?.bodyIndex === true
  useEffect(() => {
    if (fromIndex) bringToTop(figureRef.current)
  }, [fromIndex, location.key])

  const link = (next: Partial<BodyPageState>) => bodyPageLink({ ...state, ...next })
  const go = (next: Partial<BodyPageState>) => navigate(link(next))

  const onZone = (zone: Zone) => {
    const again = state.area === zone.area && (state.side ?? null) === zone.side && !state.system
    go(again ? NOTHING_SELECTED : { ...NOTHING_SELECTED, area: zone.area, side: zone.side ?? undefined })
  }
  // A body part belongs to its layer; a region, a group or an organ system stays selected across layers.
  const onLayer = (next: Layer) => go(target && target.kind !== 'zone' && target.kind !== 'area' ? { layer: next, only: undefined } : { ...NOTHING_SELECTED, layer: next })

  const title = target
    ? target.label === null
      ? t('overview.unassigned')
      : target.side
        ? `${target.label} · ${t(`figure.side.${target.side}`)}`
        : target.label
    : null
  const loaded = entries.data
  const measured = measurementCount(measurements.data)
  // For the bar on a phone: the entries, or the measurements where a body part has only those.
  const summary = title
    ? {
        title,
        count: !loaded
          ? t('common:state.loading')
          : loaded.length > 0
            ? t('overview.count', { count: loaded.length })
            : measured > 0
              ? t('measurements.count', { count: measured })
              : t('figure.none'),
      }
    : null

  // The timeline names every filter the page can set: areas, regions, groups, several areas and systems.
  const timeline = filter ? bodyTimelineLink(filter) : null
  const headRegion = overview.regions.find((region) => region.id === HEAD_REGION)
  // From a part of head or neck in another layer: the same part on the detail plate if it is drawn there on
  // its own, otherwise the whole region.
  const detail = (() => {
    if (!target || layer === 'head' || !headRegion) return null
    const zone = target.kind === 'zone' ? target.zones[0] : null
    if (zone) return zone.region === HEAD_REGION ? link({ ...NOTHING_SELECTED, layer: 'head', area: zone.also.length ? HEAD_REGION : zone.area, side: zone.side ?? undefined }) : null
    const inHead = state.area === HEAD_REGION || headRegion.areas.some((area) => area.id === state.area) || headRegion.groups?.some((group) => group.id === state.area)
    return inHead ? link({ layer: 'head', only: undefined }) : null
  })()

  const openEntry = (item: BodyEntry) => {
    if (item.url) navigate(item.url)
  }
  // The right sidebar is docked beside the page (not laid over it): the figure gives the panel room.
  const contextDocked = entry !== null && layout.contextVisible && layout.workspaceWidth > OVERLAY_BREAKPOINT

  // Escape closes one thing at a time: first the entry in the right sidebar (back to its row), then the
  // selection (back to the body part). The sidebar's content is a portal of this page, so the key reaches here.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape' || event.defaultPrevented) return
    const from = event.target as HTMLElement
    if (from.closest('input, textarea, select, [contenteditable="true"], dialog')) return
    if (entry && layout.contextVisible) {
      event.preventDefault()
      if (layout.drawer === 'right') layout.setDrawer('')
      setEntryId(null)
      figureRef.current?.querySelector<HTMLElement>(`[data-entry="${entry.id.replace(/["\\]/g, '\\$&')}"]`)?.focus()
    } else if (target) {
      event.preventDefault()
      const zone = target.zones.find((item) => item.view === view) ?? target.zones[0]
      go(NOTHING_SELECTED)
      if (zone) figureRef.current?.querySelector<HTMLElement>(`[data-zone-id="${zone.id}"]`)?.focus()
    }
  }

  return (
    <div className="stack body-overview" data-index={indexInSidebar ? 'sidebar' : 'page'} onKeyDown={onKeyDown}>
      <div ref={figureRef} className="body-anchor">
        <BodyFigure
          data={data}
          layer={layer}
          view={view}
          selected={target?.zones ?? []}
          wholeBody={
            data.wholeBody && {
              id: 'whole_body',
              ...data.wholeBody,
              to: state.area === 'whole_body' ? link(NOTHING_SELECTED) : link({ ...NOTHING_SELECTED, area: 'whole_body' }),
              selected: state.area === 'whole_body',
            }
          }
          groups={(headRegion?.groups ?? []).map((group) => ({
            id: group.id,
            label: group.label,
            count: group.count,
            to: state.area === group.id ? link(NOTHING_SELECTED) : link({ ...NOTHING_SELECTED, area: group.id }),
            selected: state.area === group.id,
          }))}
          onLayer={onLayer}
          onView={(next) => go({ figure: next })}
          onZone={onZone}
          single={contextDocked}
          summary={summary}
          fill={target !== null}
          panel={
            target && title ? (
              <BodyEntries
                title={title}
                target={target}
                actions={actions}
                only={part?.id ?? null}
                entries={entries}
                measurements={measurements}
                selectedEntry={entry?.id ?? null}
                onEntry={(item) => setEntryId(item.id)}
                onClose={() => go(NOTHING_SELECTED)}
                detailLabel={headRegion?.label ?? null}
                links={{
                  part: (id) => link({ only: id ?? undefined }),
                  region: target.region ? link({ ...NOTHING_SELECTED, area: target.region.id, side: target.region.filter.side === 'left' || target.region.filter.side === 'right' ? target.region.filter.side : undefined }) : null,
                  detail,
                  timeline,
                }}
              />
            ) : (
              <BodyHint />
            )
          }
        />
      </div>

      {!indexInSidebar && (
        <section className="body-index">
          <h2>
            <button type="button" className="body-index-toggle" aria-expanded={indexOpen} aria-controls={indexId} onClick={() => setIndexOpen(!indexOpen)}>
              <Icon name="chevron-right" />
              {t('lists.title')}
            </button>
          </h2>
          <div id={indexId} className="body-index-body" hidden={!indexOpen}>
            <BodyIndex overview={overview} state={state} />
          </div>
        </section>
      )}

      {entry && (
        <ContextPanel
          selectionKey={entry.id}
          tabs={[
            { id: 'details', content: <TimelineDetails event={entry} person={person} onOpen={() => openEntry(entry)} /> },
            { id: 'source', content: <TimelineSource event={entry} /> },
            { id: 'notes', content: <TimelineNotes event={entry} canWrite={person?.canWrite ?? false} /> },
          ]}
        />
      )}
    </div>
  )
}

export default function BodyPage() {
  const { t } = useTranslation('body')
  const { person, personId, loading } = useActivePerson()
  const [query] = useSearchParams()
  const state = useMemo(() => readBodyPageState(query), [query])
  const overview = useBodyOverview(personId)

  return (
    <Page title={t('nav.title')} breadcrumb={person?.displayName}>
      {!personId && !loading && (
        <EmptyState
          title={t('overview.noPerson')}
          icon="users"
          action={<Link className="btn primary" to="/persons">{t('overview.managePersons')}</Link>}
        />
      )}
      {(loading || (personId && overview.isPending)) && <LoadingLine label={t('common:state.loading')} />}
      {overview.error && <EmptyState error icon="alert" title={errorMessage(overview.error, t, 'body')} />}
      {overview.data && personId && <BodyWorkspace overview={overview.data} state={state} person={person ?? null} personId={personId} />}
    </Page>
  )
}
