import type { BodyOverview, BodySide } from './api'

export interface TimelineBodyFilter {
  area?: string
  system?: string
  side?: BodySide
}

export const UNASSIGNED_BODY_AREA = 'unassigned'

/**
 * Readable name of a `bodyArea` filter: one area or region, an area group ("HNO: Hals, Nase, Ohren") or several
 * areas separated by commas (a body part that bundles them: "Kopf, Gehirn, Augen und 3 weitere").
 * `more` formats the shortened list; without an overview the IDs are shown as they are.
 */
export function bodyAreaLabel(
  overview: BodyOverview | undefined,
  area: string,
  more: (list: string, count: number) => string,
): string {
  const names = new Map<string, string>()
  for (const region of overview?.regions ?? []) {
    names.set(region.id, region.label)
    for (const item of region.areas) names.set(item.id, item.label)
    for (const group of region.groups ?? []) names.set(group.id, group.label)
  }
  const labels = area.split(',').filter(Boolean).map((id) => names.get(id) ?? id)
  return labels.length > 3 ? more(labels.slice(0, 3).join(', '), labels.length - 3) : labels.join(', ')
}

export function bodyTimelineLink(filter: TimelineBodyFilter): string {
  const query = new URLSearchParams()
  if (filter.area) query.set('bodyArea', filter.area)
  if (filter.system) query.set('bodySystem', filter.system)
  if (filter.side) query.set('bodySide', filter.side)
  return query.size ? `/timeline?${query}` : '/timeline'
}

/**
 * What the body page shows, kept in its address (`/body?layer=head&area=ear&side=left`) so that reload, back
 * and forward and a shared link keep it. Everything is optional; the default is the outer layer from the front
 * with nothing selected.
 */
export interface BodyPageState {
  layer?: 'outer' | 'organs' | 'head'
  /** Which view a phone shows (wider screens show both). */
  figure?: 'front' | 'back'
  /** Selected catalogue area, region or area group (`ent`), or `unassigned`. */
  area?: string
  side?: 'left' | 'right'
  /** Selected organ system (instead of an area). */
  system?: string
  /** Area the list of entries is narrowed to. */
  only?: string
}

export function readBodyPageState(query: URLSearchParams): BodyPageState {
  const layer = query.get('layer')
  const side = query.get('side')
  const system = query.get('system') || undefined
  return {
    layer: layer === 'organs' || layer === 'head' ? layer : 'outer',
    figure: query.get('fig') === 'back' ? 'back' : 'front',
    area: system ? undefined : query.get('area') || undefined,
    side: side === 'left' || side === 'right' ? side : undefined,
    system,
    only: query.get('only') || undefined,
  }
}

export function bodyPageLink(state: BodyPageState): string {
  const query = new URLSearchParams()
  if (state.layer && state.layer !== 'outer') query.set('layer', state.layer)
  if (state.figure === 'back') query.set('fig', 'back')
  if (state.system) query.set('system', state.system)
  else if (state.area) {
    query.set('area', state.area)
    if (state.side) query.set('side', state.side)
    if (state.only) query.set('only', state.only)
  }
  return query.size ? `/body?${query}` : '/body'
}
