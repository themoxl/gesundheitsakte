import { describe, expect, it } from 'vitest'
import { CATALOG_AREAS, CATALOG_REGIONS, makeOverview } from './overview.fixture'
import { ALL_ZONES, layerFor, LAYERS, readOverview, shapesOf, ZONES, type Zone } from './zones'

const zone = (id: string): Zone => ALL_ZONES.find((candidate) => candidate.id === id)!
const ids = (zones: readonly Zone[]) => zones.map((candidate) => candidate.id).sort()

describe('body figure zones', () => {
  it('maps every zone to a shape and to known catalogue IDs', () => {
    expect(new Set(ALL_ZONES.map((candidate) => candidate.id)).size).toBe(ALL_ZONES.length)
    for (const candidate of ALL_ZONES) {
      const shape = shapesOf(candidate.view, candidate.layer)[candidate.shape]
      expect(shape?.d, candidate.id).toBeTruthy()
      expect(shape.inert, candidate.id).toBeFalsy()
      expect(CATALOG_AREAS, candidate.id).toContain(candidate.area)
      expect(CATALOG_REGIONS, candidate.id).toContain(candidate.region)
      for (const id of candidate.also) expect(CATALOG_AREAS, candidate.id).toContain(id)
    }
  })

  it('leaves no tappable shape without a zone', () => {
    for (const view of ['front', 'back'] as const) {
      for (const layer of LAYERS) {
        const used = new Set(ZONES[view][layer].map((candidate) => candidate.shape))
        const tappable = Object.entries(shapesOf(view, layer)).filter(([, shape]) => !shape.inert)
        expect(tappable.map(([key]) => key).filter((key) => !used.has(key))).toEqual([])
      }
    }
  })

  it('covers the zones of the brief in every layer', () => {
    const areas = (view: 'front' | 'back', layer: (typeof LAYERS)[number]) => new Set(ZONES[view][layer].map((candidate) => candidate.area))
    expect([...areas('front', 'outer')].sort()).toEqual(
      ['abdomen', 'ankle', 'arm', 'chest', 'ear', 'elbow', 'foot', 'hand', 'head', 'hip', 'knee', 'leg', 'neck', 'pelvis', 'shoulder', 'wrist'].sort(),
    )
    for (const area of ['back_spine', 'cervical_spine', 'thoracic_spine', 'lumbar_spine', 'sacrum']) expect(areas('back', 'outer')).toContain(area)
    for (const area of ['brain', 'thyroid', 'lungs', 'heart', 'liver', 'gallbladder', 'stomach', 'spleen', 'pancreas', 'kidney', 'bowel', 'bladder']) {
      expect(areas('front', 'organs')).toContain(area)
    }
    expect([...areas('back', 'organs')].sort()).toEqual(['cervical_spine', 'kidney', 'lumbar_spine', 'sacrum', 'thoracic_spine'])
    // Head and neck in detail: every area of the region is a part of its own, eyes and ears on both sides.
    expect([...areas('front', 'head')].sort()).toEqual(['brain', 'ear', 'eye', 'head', 'mouth_teeth', 'neck', 'nose_sinuses', 'throat_larynx', 'thyroid'])
    expect(ZONES.front.head.filter((candidate) => candidate.side !== null).map((candidate) => candidate.id).sort()).toEqual([
      'front.head.ear:left',
      'front.head.ear:right',
      'front.head.eye:left',
      'front.head.eye:right',
    ])
    expect(ZONES.front.head.every((candidate) => candidate.also.length === 0 && candidate.region === 'head_neck')).toBe(true)
    expect(ZONES.back.head).toEqual([])
  })

  it('orders zones top to bottom with the person’s right before the left', () => {
    const order = ZONES.front.outer.map((candidate) => candidate.id.replace('front.outer.', ''))
    expect(order.slice(0, 4)).toEqual(['head', 'ear:right', 'ear:left', 'neck'])
    expect(order.indexOf('knee:right')).toBe(order.indexOf('knee:left') - 1)
    expect(order.indexOf('knee:left')).toBeLessThan(order.indexOf('ankle:right'))
    expect(order[order.length - 1]).toBe('foot:left')
  })

  it('mirrors the front view for the viewer and not the back view', () => {
    expect(zone('front.outer.knee:right').shape).toBe('knee:left')
    expect(zone('back.outer.knee:right').shape).toBe('knee:right')
    expect(zone('front.organs.kidney:right').shape).toBe('kidney:left')
    expect(zone('back.organs.kidney:right').shape).toBe('kidney:right')
    expect(zone('front.head.eye:right').shape).toBe('eye:left')
  })

  it('marks a paired zone by its own side', () => {
    const data = readOverview(makeOverview({ knee: [0, 2] }))
    const right = data.status(zone('front.outer.knee:right'))!
    expect(right).toMatchObject({ label: 'Knie', marked: true, count: 2, filter: { area: 'knee', side: 'right' }, areas: [] })
    expect(right.region).toMatchObject({ label: 'Bein & Fuß', count: 2, wide: 0, filter: { area: 'lower_limb', side: 'right' } })
    expect(data.status(zone('front.outer.knee:left'))).toMatchObject({ marked: false, count: 0 })
    expect(data.status(zone('back.outer.knee:right'))).toMatchObject({ marked: true, count: 2 })
  })

  it('reports entries for a whole region on every zone of that region and side', () => {
    const data = readOverview(makeOverview({ lower_limb: [0, 1], head_neck: 2 }))
    for (const id of ['hip', 'leg', 'knee', 'ankle', 'foot']) {
      expect(data.status(zone(`front.outer.${id}:right`))).toMatchObject({ marked: false, region: { wide: 1, count: 1 } })
      expect(data.status(zone(`front.outer.${id}:left`))).toMatchObject({ marked: false, region: { wide: 0, count: 0 } })
    }
    for (const id of ['head', 'neck', 'ear:left']) expect(data.status(zone(`front.outer.${id}`))!.region.wide).toBe(2)
    expect(data.status(zone('front.outer.chest'))!.region.wide).toBe(0)
  })

  it('never sums the areas of a bundled zone and asks for all of them at once', () => {
    const one = readOverview(makeOverview({ brain: 2 })).status(zone('front.outer.head'))!
    expect(one).toMatchObject({ marked: true, count: 2, markedAreas: 1, filter: { area: 'head,brain,eye,ear,nose_sinuses,mouth_teeth' } })
    expect(one.areas.map((area) => [area.id, area.count])).toEqual([
      ['head', 0],
      ['brain', 2],
      ['eye', 0],
      ['ear', 0],
      ['nose_sinuses', 0],
      ['mouth_teeth', 0],
    ])
    const several = readOverview(makeOverview({ brain: 2, ear: [1, 0] })).status(zone('front.outer.head'))!
    expect(several).toMatchObject({ marked: true, count: null, markedAreas: 2 })
    expect(several.areas.find((area) => area.id === 'ear')).toMatchObject({ count: 1, filter: { area: 'ear' } })
  })

  it('lets the chest stand for its region and tints the back only for entries about the back as a whole', () => {
    const data = readOverview(makeOverview({ heart: 3, lungs: [1, 0], lumbar_spine: 2 }))
    const chest = data.status(zone('front.outer.chest'))!
    expect(chest).toMatchObject({ marked: true, count: 4, filter: { area: 'chest' } })
    expect(chest.areas[0]).toMatchObject({ id: 'chest', count: 0, filter: null })
    expect(data.status(zone('front.organs.lungs:left'))).toMatchObject({ marked: true, count: 1, filter: { area: 'lungs', side: 'left' } })
    expect(data.status(zone('front.organs.lungs:right'))).toMatchObject({ marked: false, count: 0 })

    expect(data.status(zone('back.outer.back'))).toMatchObject({ marked: false, count: 2, filter: { area: 'back_spine' } })
    expect(data.status(zone('back.outer.lumbar'))).toMatchObject({ marked: true, count: 2, filter: { area: 'lumbar_spine' } })
    const whole = readOverview(makeOverview({ back_spine: 1 }))
    expect(whole.status(zone('back.outer.back'))).toMatchObject({ marked: true, count: 1 })
    expect(whole.status(zone('back.outer.lumbar'))).toMatchObject({ marked: false, region: { wide: 1 } })
  })

  it('resolves a selected part of the figure: both views, its filter and the areas to narrow it to', () => {
    const data = readOverview(makeOverview({ knee: [0, 2], brain: 2, ear: [1, 0], heart: 3 }))
    const knee = data.resolve({ area: 'knee', side: 'right' }, 'outer')!
    expect(knee).toMatchObject({ kind: 'zone', label: 'Knie', side: 'right', count: 2, filter: { area: 'knee', side: 'right' }, parts: [] })
    expect(ids(knee.zones)).toEqual(['back.outer.knee:right', 'front.outer.knee:right'])
    expect(knee.region).toMatchObject({ id: 'lower_limb', count: 2 })

    const head = data.resolve({ area: 'head' }, 'outer')!
    expect(head).toMatchObject({ kind: 'zone', label: 'Kopf', count: null, filter: { area: 'head,brain,eye,ear,nose_sinuses,mouth_teeth' } })
    expect(ids(head.zones)).toEqual(['back.outer.head', 'front.outer.head'])
    expect(head.parts.map((part) => [part.id, part.count])).toEqual([['head', 0], ['brain', 2], ['eye', 0], ['ear', 1], ['nose_sinuses', 0], ['mouth_teeth', 0]])
    // On the detail plate the head is only what no structure covers: one area, nothing to narrow.
    expect(data.resolve({ area: 'head' }, 'head')).toMatchObject({ kind: 'zone', count: 0, filter: { area: 'head' }, parts: [] })

    const chest = data.resolve({ area: 'chest' }, 'outer')!
    expect(chest).toMatchObject({ kind: 'zone', label: 'Brustkorb', count: 3, filter: { area: 'chest' }, region: null })
    expect(chest.parts.map((part) => part.id)).toEqual(['heart', 'lungs', 'breast', 'ribs'])
  })

  it('resolves a pair without a side, a region, an area without a shape, a system and the unassigned entries', () => {
    const data = readOverview(makeOverview({ knee: [1, 2], ribs: [0, 1], lower_limb: [0, 1] }))
    const knees = data.resolve({ area: 'knee' }, 'outer')!
    expect(knees).toMatchObject({ kind: 'area', label: 'Knie', side: null, count: 3, filter: { area: 'knee' } })
    expect(knees.zones).toHaveLength(4)

    const legs = data.resolve({ area: 'lower_limb', side: 'right' }, 'outer')!
    expect(legs).toMatchObject({ kind: 'region', label: 'Bein & Fuß', side: 'right', count: 3, filter: { area: 'lower_limb', side: 'right' }, region: null })
    expect(legs.zones).toHaveLength(10)
    expect(legs.zones.every((candidate) => candidate.side === 'right')).toBe(true)
    expect(legs.parts.map((part) => [part.id, part.count])).toEqual([['knee', 2]])

    const ribs = data.resolve({ area: 'ribs' }, 'outer')!
    expect(ribs).toMatchObject({ kind: 'area', label: 'Rippen', count: 1, filter: { area: 'ribs' } })
    expect(ids(ribs.zones)).toEqual(['front.outer.chest'])

    const overview = makeOverview({ ear: [1, 0] })
    overview.systems = [{ id: 'sensory', label: 'Sinnesorgane', count: 1, measurements: 0 }]
    overview.unassigned = 2
    const other = readOverview(overview)
    expect(other.resolve({ system: 'sensory' }, 'outer')).toMatchObject({ kind: 'system', label: 'Sinnesorgane', count: 1, filter: { system: 'sensory' }, zones: [] })
    expect(other.resolve({ area: 'unassigned' }, 'outer')).toMatchObject({ kind: 'unassigned', label: null, count: 2, filter: { area: 'unassigned' }, zones: [] })
    expect(other.resolve({ area: 'nothing' }, 'outer')).toBeNull()
    expect(other.resolve({}, 'outer')).toBeNull()
  })

  it('selects ears, nose and throat together through the area group of the server', () => {
    const data = readOverview(makeOverview({ ear: [1, 0], nose_sinuses: 2, throat_larynx: 1, brain: 4 }))
    expect(data.members('ent')).toEqual(['ear', 'nose_sinuses', 'throat_larynx'])
    const ent = data.resolve({ area: 'ent' }, 'head')!
    expect(ent).toMatchObject({ kind: 'group', label: 'HNO: Hals, Nase, Ohren', count: 4, filter: { area: 'ent' } })
    expect(ids(ent.zones)).toEqual(['front.head.ear:left', 'front.head.ear:right', 'front.head.larynx', 'front.head.nose'])
    expect(ent.parts.map((part) => [part.id, part.count, part.filter])).toEqual([
      ['ear', 1, { area: 'ear', side: undefined }],
      ['nose_sinuses', 2, { area: 'nose_sinuses', side: undefined }],
      ['throat_larynx', 1, { area: 'throat_larynx', side: undefined }],
    ])
    expect(ent.region).toMatchObject({ id: 'head_neck', count: 8 })
  })

  it('finds the layer in which an area is drawn as a part of its own', () => {
    expect(layerFor('knee', 'outer')).toBe('outer')
    expect(layerFor('knee', 'head')).toBe('outer')
    expect(layerFor('liver', 'outer')).toBe('organs')
    expect(layerFor('mouth_teeth', 'outer')).toBe('head')
    expect(layerFor('eye', 'organs')).toBe('head')
    expect(layerFor('thyroid', 'organs')).toBe('organs')
    expect(layerFor('thyroid', 'outer')).toBe('head')
    // The group needs all of its members: the ears alone (outer layer) are not enough.
    expect(layerFor('ent', 'outer', ['ear', 'nose_sinuses', 'throat_larynx'])).toBe('head')
    // A region stays where it has parts; an area without a shape goes to the part that covers it.
    expect(layerFor('abdomen_pelvis', 'organs')).toBe('organs')
    expect(layerFor('lower_limb', 'head')).toBe('outer')
    expect(layerFor('ribs', 'organs')).toBe('outer')
    // A part that stands for nothing else is preferred: "Hals" and "Kopf" of the index are the single areas of
    // the head plate, not the neck and head of the whole figure with everything in them.
    expect(layerFor('neck', 'outer')).toBe('head')
    expect(layerFor('head', 'outer')).toBe('head')
    expect(layerFor('head', 'organs')).toBe('head')
    expect(layerFor('ear', 'outer')).toBe('outer')
    // The abdomen exists only as the part that holds its organs.
    expect(layerFor('abdomen', 'organs')).toBe('outer')
  })

  it('knows where lab values and vital signs belong without adding up areas', () => {
    const data = readOverview(makeOverview({ thyroid: 1 }, { liver: 5, gallbladder: 5, thyroid: 2, heart: 3 }))
    // A single organ: the number of the overview.
    expect(data.status(zone('front.organs.liver'))).toMatchObject({ marked: false, count: 0, measured: true, measurements: 5 })
    expect(data.status(zone('front.organs.thyroid'))).toMatchObject({ marked: true, count: 1, measured: true, measurements: 2 })
    expect(data.status(zone('front.organs.stomach'))).toMatchObject({ measured: false, measurements: 0 })
    // A part that bundles areas: only that there are values (one lab panel can belong to two of its areas).
    expect(data.status(zone('front.outer.abdomen'))).toMatchObject({ marked: false, measured: true, measurements: null })
    expect(data.status(zone('front.outer.pelvis'))).toMatchObject({ measured: false, measurements: 0 })
    // A part that stands for its region: the number of the region row.
    expect(data.status(zone('front.outer.chest'))).toMatchObject({ measured: true, measurements: 3 })
    // Paired parts have no side for values: both carry them.
    const kidneys = readOverview(makeOverview({}, { kidney: 3 }))
    expect(kidneys.status(zone('front.organs.kidney:left'))).toMatchObject({ measured: true, measurements: 3 })
    expect(kidneys.status(zone('back.organs.kidney:right'))).toMatchObject({ measured: true, measurements: 3 })
    // The areas to narrow to carry their own numbers; a region offers the areas with values too.
    const abdomen = data.resolve({ area: 'abdomen' }, 'outer')!
    expect(abdomen.parts.filter((part) => part.measurements > 0).map((part) => [part.id, part.count, part.measurements])).toEqual([['liver', 0, 5], ['gallbladder', 0, 5]])
    expect(data.resolve({ area: 'abdomen_pelvis' }, 'outer')!.parts.map((part) => part.id)).toEqual(['liver', 'gallbladder'])
  })

  it('offers the whole-body chip only with entries', () => {
    expect(readOverview(makeOverview()).wholeBody).toBeNull()
    expect(readOverview(makeOverview({ whole_body: 3 })).wholeBody).toEqual({ label: 'Ganzkörper', count: 3 })
  })
})
