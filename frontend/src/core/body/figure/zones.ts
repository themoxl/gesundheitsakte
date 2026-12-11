/**
 * Which shape of the figure stands for which entry of the body catalogue, and what the record holds for it.
 * Area and region IDs are the ones of `backend/app/core/body/catalog.py`; labels always come from the API.
 */
import type { BodyOverview, BodySide } from '../api'
import { UNASSIGNED_BODY_AREA, type TimelineBodyFilter } from '../links'
import { FIGURE, type Shape, type ViewId } from './geometry'

export const LAYERS = ['outer', 'organs', 'head'] as const
export type Layer = (typeof LAYERS)[number]
export type PersonSide = 'left' | 'right'
type Area = BodyOverview['regions'][number]['areas'][number]

export interface Zone {
  /** Unique per figure: `front.outer.knee:left`. */
  id: string
  view: ViewId
  layer: Layer
  /** Key of the shape in the layer's shapes of `FIGURE[view]` (see `shapesOf`). */
  shape: string
  /** Primary catalogue area. */
  area: string
  /** Further catalogue areas the zone stands for; offered as filters when the zone is selected. */
  also: readonly string[]
  /** The person's side for paired zones. */
  side: PersonSide | null
  region: string
  /** The zone stands for its whole region (chest, back): count and filter are the region's. */
  wholeRegion: boolean
  /**
   * The other areas of the region have zones of their own in the same view (spine sections on the back), so
   * only entries recorded for the region as a whole tint this zone.
   */
  partsShown: boolean
}

interface ZoneSpec {
  shape: string
  area: string
  also?: readonly string[]
  region: string
  paired?: boolean
  wholeRegion?: boolean
  partsShown?: boolean
}

const HEAD = ['brain', 'eye', 'ear', 'nose_sinuses', 'mouth_teeth'] as const
const ARM: ZoneSpec[] = ['shoulder', 'arm', 'elbow', 'wrist', 'hand'].map((area) => ({ shape: area, area, region: 'upper_limb', paired: true }))
const LEG: ZoneSpec[] = ['hip', 'leg', 'knee', 'ankle', 'foot'].map((area) => ({ shape: area, area, region: 'lower_limb', paired: true }))
const SPINE: ZoneSpec[] = [
  { shape: 'cervical', area: 'cervical_spine', region: 'back_spine' },
  { shape: 'thoracic', area: 'thoracic_spine', region: 'back_spine' },
  { shape: 'lumbar', area: 'lumbar_spine', region: 'back_spine' },
  { shape: 'sacrum', area: 'sacrum', region: 'back_spine' },
]
const PELVIS: ZoneSpec = { shape: 'pelvis', area: 'pelvis', also: ['bladder', 'reproductive_organs'], region: 'abdomen_pelvis' }
const inHead = (shape: string, area: string, paired = false): ZoneSpec => ({ shape, area, region: 'head_neck', paired })

const SPECS: Record<ViewId, Record<Layer, ZoneSpec[]>> = {
  front: {
    outer: [
      { shape: 'head', area: 'head', also: HEAD, region: 'head_neck' },
      { shape: 'ear', area: 'ear', region: 'head_neck', paired: true },
      { shape: 'neck', area: 'neck', also: ['throat_larynx', 'thyroid'], region: 'head_neck' },
      { shape: 'chest', area: 'chest', also: ['heart', 'lungs', 'breast', 'ribs'], region: 'chest', wholeRegion: true },
      {
        shape: 'abdomen',
        area: 'abdomen',
        also: ['stomach', 'bowel', 'liver', 'gallbladder', 'pancreas', 'spleen', 'kidney'],
        region: 'abdomen_pelvis',
      },
      PELVIS,
      ...ARM,
      ...LEG,
    ],
    organs: [
      { shape: 'head', area: 'head', also: ['eye', 'ear', 'nose_sinuses', 'mouth_teeth'], region: 'head_neck' },
      { shape: 'ear', area: 'ear', region: 'head_neck', paired: true },
      { shape: 'brain', area: 'brain', region: 'head_neck' },
      { shape: 'larynx', area: 'throat_larynx', region: 'head_neck' },
      { shape: 'thyroid', area: 'thyroid', region: 'head_neck' },
      { shape: 'lungs', area: 'lungs', region: 'chest', paired: true },
      { shape: 'heart', area: 'heart', region: 'chest' },
      { shape: 'liver', area: 'liver', region: 'abdomen_pelvis' },
      { shape: 'gallbladder', area: 'gallbladder', region: 'abdomen_pelvis' },
      { shape: 'stomach', area: 'stomach', region: 'abdomen_pelvis' },
      { shape: 'spleen', area: 'spleen', region: 'abdomen_pelvis' },
      { shape: 'pancreas', area: 'pancreas', region: 'abdomen_pelvis' },
      { shape: 'kidney', area: 'kidney', region: 'abdomen_pelvis', paired: true },
      { shape: 'bowel', area: 'bowel', region: 'abdomen_pelvis' },
      { shape: 'bladder', area: 'bladder', region: 'abdomen_pelvis' },
      { shape: 'reproductive', area: 'reproductive_organs', region: 'abdomen_pelvis' },
    ],
    // Head and neck in detail: every area of the region is a part of its own, nothing is bundled.
    head: [
      inHead('head', 'head'),
      inHead('brain', 'brain'),
      inHead('eye', 'eye', true),
      inHead('ear', 'ear', true),
      inHead('nose', 'nose_sinuses'),
      inHead('mouth', 'mouth_teeth'),
      inHead('larynx', 'throat_larynx'),
      inHead('thyroid', 'thyroid'),
      inHead('neck', 'neck'),
    ],
  },
  back: {
    outer: [
      { shape: 'head', area: 'head', also: HEAD, region: 'head_neck' },
      {
        shape: 'back',
        area: 'back_spine',
        also: ['cervical_spine', 'thoracic_spine', 'lumbar_spine', 'sacrum'],
        region: 'back_spine',
        wholeRegion: true,
        partsShown: true,
      },
      ...SPINE,
      PELVIS,
      ...ARM,
      ...LEG,
    ],
    organs: [...SPINE, { shape: 'kidney', area: 'kidney', region: 'abdomen_pelvis', paired: true }],
    head: [],
  },
}

export const shapesOf = (view: ViewId, layer: Layer): Record<string, Shape> =>
  layer === 'outer' ? FIGURE[view].surface : layer === 'organs' ? FIGURE[view].organs : FIGURE[view].head

/** The front view is a mirror for the viewer: the person's right side is on the viewer's left. */
const viewerSide = (view: ViewId, side: PersonSide): PersonSide => (view === 'back' ? side : side === 'left' ? 'right' : 'left')

function build(view: ViewId, layer: Layer): Zone[] {
  const shapes = shapesOf(view, layer)
  const zones = SPECS[view][layer].flatMap((spec): Zone[] => {
    const base = {
      view,
      layer,
      area: spec.area,
      also: spec.also ?? [],
      region: spec.region,
      wholeRegion: spec.wholeRegion ?? false,
      partsShown: spec.partsShown ?? false,
    }
    if (!spec.paired) return [{ ...base, id: `${view}.${layer}.${spec.shape}`, shape: spec.shape, side: null }]
    return (['right', 'left'] as const).map((side) => {
      const shape = `${spec.shape}:${viewerSide(view, side)}`
      return { ...base, id: `${view}.${layer}.${spec.shape}:${side}`, shape, side }
    })
  })
  // Keyboard order: top to bottom, the person's right before the left.
  const top = (zone: Zone) => shapes[zone.shape].anchors[0][1]
  const rank = (zone: Zone) => (zone.side === 'right' ? 0 : zone.side === 'left' ? 2 : 1)
  return zones.sort((a, b) => top(a) - top(b) || rank(a) - rank(b))
}

export const ZONES: Record<ViewId, Record<Layer, Zone[]>> = {
  front: { outer: build('front', 'outer'), organs: build('front', 'organs'), head: build('front', 'head') },
  back: { outer: build('back', 'outer'), organs: build('back', 'organs'), head: build('back', 'head') },
}

export const ALL_ZONES: Zone[] = (['front', 'back'] as const).flatMap((view) => LAYERS.flatMap((layer) => ZONES[view][layer]))

const inLayer = (layer: Layer): Zone[] => [...ZONES.front[layer], ...ZONES.back[layer]]

/**
 * The layer in which an area, region or area group is best looked at: the current one if it draws the area as a
 * part of its own (a group: every member; a region: any of its parts), otherwise the first that does (the body
 * surface, then head and neck, then the organs). An area without a shape anywhere (ribs) goes to the layer
 * with the part that covers it.
 */
export function layerFor(area: string, current: Layer, members: readonly string[] = []): Layer {
  const order = ['outer', 'head', 'organs'] as const
  // A part of its own that stands for nothing else: "Hals" on the head plate, not the neck of the whole figure
  // that also stands for throat and thyroid.
  const exact = (layer: Layer) => members.length === 0 && inLayer(layer).some((zone) => zone.area === area && zone.also.length === 0)
  const own = (layer: Layer) => {
    const zones = inLayer(layer)
    return members.length > 0 ? members.every((member) => zones.some((zone) => zone.area === member)) : zones.some((zone) => zone.area === area)
  }
  const region = (layer: Layer) => inLayer(layer).some((zone) => zone.region === area)
  const covered = (layer: Layer) => inLayer(layer).some((zone) => zone.also.includes(area))
  if (exact(current) || region(current)) return current
  const precise = order.find(exact)
  if (precise) return precise
  if (own(current)) return current
  return order.find(own) ?? order.find(region) ?? (covered(current) ? current : order.find(covered)) ?? current
}

export interface AreaCount {
  id: string
  label: string
  count: number
  /** Lab values and vital signs that belong to the area (not part of `count`). */
  measurements: number
  /** Timeline filter that shows exactly these entries, if there is one. */
  filter: TimelineBodyFilter | null
}

interface RegionInfo {
  id: string
  label: string
  /** All entries of the region (on the zone's side for arms and legs). */
  count: number
  /** Entries recorded for the region as a whole: "somewhere in here". */
  wide: number
  /** Lab values and vital signs anywhere in the region. */
  measurements: number
  filter: TimelineBodyFilter
}

export interface ZoneStatus {
  /** Label of the primary area. */
  label: string
  /** Any of the zone's areas has entries. */
  marked: boolean
  /** Exact number of entries, or `null` when several areas have entries and the sum could count twice. */
  count: number | null
  /** Areas with entries (for "entries in 3 areas"). */
  markedAreas: number
  /** Lab values or vital signs belong to the zone: the record has something here even without entries. */
  measured: boolean
  /**
   * Their number where the overview knows it for the zone as a whole. `null` for several areas together: one
   * lab panel can belong to two of them, so the numbers of the areas must not be added up.
   */
  measurements: number | null
  /** Everything the zone stands for: all of its areas, or its region. */
  filter: TimelineBodyFilter
  /** Bundled zones only: every area with its exact count. */
  areas: AreaCount[]
  region: RegionInfo
}

/** What the person selected: a catalogue area, region or area group (with an optional side), or an organ system. */
export interface Selection {
  area?: string
  side?: PersonSide
  system?: string
}

/** A selection resolved against the record: what to call it, what to load, what to highlight. */
export interface Target {
  kind: 'zone' | 'area' | 'region' | 'group' | 'system' | 'unassigned'
  /** Name from the catalogue; `null` for the entries without a body assignment (the page has a text for it). */
  label: string | null
  side: PersonSide | null
  /** Timeline filter for everything the selection stands for. */
  filter: TimelineBodyFilter
  /** Number of entries where the overview knows it exactly. */
  count: number | null
  /** Areas the list can be narrowed to (bundled zones, regions, groups). */
  parts: AreaCount[]
  /** Zones to highlight in the layer the selection was resolved for (both views). */
  zones: Zone[]
  /** The region around the selection, for "everything in …"; `null` when the selection is a region itself. */
  region: RegionInfo | null
}

export interface FigureData {
  status: (zone: Zone) => ZoneStatus | null
  resolve: (selection: Selection, layer: Layer) => Target | null
  /** Members of an area group (`ent`), empty for anything else. */
  members: (id: string) => readonly string[]
  wholeBody: { label: string; count: number } | null
}

const sideOf = (area: Area, side: PersonSide | null | undefined): BodySide | undefined => (side && area.sided ? side : undefined)
/** "Ohren" in a list, "Ohr" together with a side ("Ohr · links"). */
const nameOf = (area: Area, side: PersonSide | null | undefined): string => (sideOf(area, side) ? (area.labelOne ?? area.label) : area.label)

/** Entries recorded for exactly this area (and side). */
function own(area: Area, side: PersonSide | null | undefined): number {
  if (side && area.sided) return (side === 'left' ? area.directLeft : area.directRight) ?? 0
  return area.direct ?? 0
}

/** Everything shown under an area or region row (and side). */
function total(area: Area, side: PersonSide | null | undefined): number {
  if (side && area.sided) return (side === 'left' ? area.left : area.right) ?? 0
  return area.count
}

export function readOverview(overview: BodyOverview): FigureData {
  const areas = new Map<string, Area>()
  const regionOf = new Map<string, string>()
  const regions = new Map<string, { label: string; row: Area | undefined; areas: Area[] }>()
  const groups = new Map<string, { id: string; label: string; count: number; members: string[]; region: string }>()
  for (const region of overview.regions) {
    regions.set(region.id, { label: region.label, row: region.areas.find((area) => area.id === region.id), areas: region.areas })
    for (const area of region.areas) {
      areas.set(area.id, area)
      regionOf.set(area.id, region.id)
    }
    for (const group of region.groups ?? []) groups.set(group.id, { ...group, region: region.id })
  }
  const systems = new Map(overview.systems.map((system) => [system.id, system]))
  const whole = overview.regions.find((region) => region.id === 'whole_body')

  const regionInfo = (id: string, side: PersonSide | null | undefined): RegionInfo | null => {
    const region = regions.get(id)
    if (!region) return null
    const row = region.row
    const regionSide = row ? sideOf(row, side) : undefined
    return {
      id,
      label: row && regionSide ? nameOf(row, side) : region.label,
      count: row ? total(row, side) : 0,
      wide: row ? own(row, side) : 0,
      measurements: row?.measurements ?? 0,
      filter: { area: id, side: regionSide },
    }
  }
  const part = (area: Area, side: PersonSide | null | undefined, region: string): AreaCount => ({
    id: area.id,
    label: nameOf(area, side),
    count: own(area, side),
    measurements: area.measurements ?? 0,
    // A region's own row has no filter of its own: its ID selects the whole region.
    filter: area.id === region ? null : { area: area.id, side: sideOf(area, side) },
  })

  const status = (zone: Zone): ZoneStatus | null => {
    const primary = areas.get(zone.area)
    const region = regionInfo(zone.region, zone.side)
    if (!primary || !region) return null
    const listed = [primary, ...zone.also.flatMap((id) => areas.get(id) ?? [])].map((area) => part(area, zone.side, zone.region))
    const withEntries = listed.filter((area) => area.count > 0)
    const withValues = listed.filter((area) => area.measurements > 0)
    const bundled = listed.length > 1
    return {
      label: nameOf(primary, zone.side),
      marked: zone.partsShown ? listed[0].count > 0 : zone.wholeRegion ? region.count > 0 : withEntries.length > 0,
      count: zone.wholeRegion ? region.count : withEntries.length > 1 ? null : (withEntries[0]?.count ?? 0),
      markedAreas: withEntries.length,
      // Where the parts are drawn themselves (the back with its spine sections) they carry the mark.
      measured: zone.partsShown ? false : zone.wholeRegion ? region.measurements > 0 : withValues.length > 0,
      measurements: zone.partsShown ? 0 : zone.wholeRegion ? region.measurements : bundled ? (withValues.length > 0 ? null : 0) : listed[0].measurements,
      filter: zone.wholeRegion ? region.filter : { area: listed.map((area) => area.id).join(','), side: sideOf(primary, zone.side) },
      areas: bundled ? listed : [],
      region,
    }
  }

  const resolve = (selection: Selection, layer: Layer): Target | null => {
    if (selection.system) {
      const system = systems.get(selection.system)
      if (!system) return null
      return { kind: 'system', label: system.label, side: null, filter: { system: system.id }, count: system.count, parts: [], zones: [], region: null }
    }
    const { area: id, side = null } = selection
    if (!id) return null
    if (id === UNASSIGNED_BODY_AREA) {
      return { kind: 'unassigned', label: null, side: null, filter: { area: id }, count: overview.unassigned, parts: [], zones: [], region: null }
    }
    const zones = inLayer(layer)
    const onSide = (zone: Zone) => !side || !zone.side || zone.side === side

    // A part of the figure in this layer. A paired part without a side means both of them.
    const parts = zones.filter((zone) => zone.area === id && onSide(zone))
    const exact = parts.find((zone) => zone.side === side)
    const zoneStatus = exact && status(exact)
    if (exact && zoneStatus) {
      return {
        kind: 'zone',
        label: zoneStatus.label,
        side: exact.side,
        filter: zoneStatus.filter,
        count: zoneStatus.count,
        parts: zoneStatus.areas.filter((item) => item.filter !== null),
        zones: parts,
        region: exact.wholeRegion ? null : zoneStatus.region,
      }
    }

    const group = groups.get(id)
    if (group) {
      return {
        kind: 'group',
        label: group.label,
        side: null,
        filter: { area: group.id },
        count: group.count,
        parts: group.members.flatMap((member) => areas.get(member) ?? []).map((member) => part(member, null, group.region)),
        zones: zones.filter((zone) => group.members.includes(zone.area)),
        region: regionInfo(group.region, null),
      }
    }

    const region = regions.get(id)
    if (region) {
      const info = regionInfo(id, side)!
      return {
        kind: 'region',
        label: info.label,
        side: info.filter.side === 'left' || info.filter.side === 'right' ? info.filter.side : null,
        filter: info.filter,
        count: info.count,
        parts: region.areas
          .filter((item) => item.id !== id && (total(item, side) > 0 || (item.measurements ?? 0) > 0))
          .map((item) => ({ ...part(item, side, id), count: total(item, side) })),
        zones: zones.filter((zone) => zone.region === id && onSide(zone)),
        region: null,
      }
    }

    const area = areas.get(id)
    if (!area) return null
    const areaSide = side && area.sided ? side : null
    return {
      kind: 'area',
      label: nameOf(area, areaSide),
      side: areaSide,
      filter: { area: id, side: areaSide ?? undefined },
      count: total(area, side),
      parts: [],
      // Both parts of a pair, or the part of the figure that covers an area without a shape of its own.
      zones: parts.length > 0 ? parts : zones.filter((zone) => zone.also.includes(id)),
      region: regionInfo(regionOf.get(id) ?? '', areaSide),
    }
  }

  return {
    status,
    resolve,
    members: (id) => groups.get(id)?.members ?? [],
    wholeBody: whole && whole.count > 0 ? { label: whole.label, count: whole.count } : null,
  }
}
