/**
 * Synthetic body overview for tests: the catalogue of `backend/app/core/body/catalog.py` with invented counts.
 * `entries` maps an area ID to its count, or to `[left, right]` for paired areas. A region ID counts entries
 * recorded for the region as a whole. `measurements` maps an area ID to its number of lab values and vital signs.
 */
import type { BodyOverview } from '../api'

type Row = readonly [id: string, label: string, sided?: boolean]
/** Names of one of a pair, as the server sends them (a few; the others fall back to the label). */
const ONE_OF_A_PAIR: Record<string, string> = { ear: 'Ohr', eye: 'Auge', knee: 'Knie', shoulder: 'Schulter', lower_limb: 'Bein & Fuß', upper_limb: 'Arm & Hand' }

const CATALOG: ReadonlyArray<readonly [region: Row, areas: readonly Row[]]> = [
  [
    ['head_neck', 'Kopf & Hals'],
    [
      ['head', 'Kopf'],
      ['brain', 'Gehirn'],
      ['eye', 'Augen', true],
      ['ear', 'Ohren', true],
      ['nose_sinuses', 'Nase & Nebenhöhlen'],
      ['mouth_teeth', 'Mund, Zähne & Kiefer'],
      ['throat_larynx', 'Rachen & Kehlkopf'],
      ['neck', 'Hals'],
      ['thyroid', 'Schilddrüse'],
    ],
  ],
  [
    ['chest', 'Brustkorb'],
    [
      ['heart', 'Herz'],
      ['lungs', 'Lunge', true],
      ['breast', 'Brust', true],
      ['ribs', 'Rippen', true],
    ],
  ],
  [
    ['abdomen_pelvis', 'Bauch & Becken'],
    [
      ['abdomen', 'Bauch'],
      ['pelvis', 'Becken'],
      ['stomach', 'Magen'],
      ['bowel', 'Darm'],
      ['liver', 'Leber'],
      ['gallbladder', 'Galle & Gallenwege'],
      ['pancreas', 'Bauchspeicheldrüse'],
      ['spleen', 'Milz'],
      ['kidney', 'Nieren', true],
      ['bladder', 'Harnblase'],
      ['reproductive_organs', 'Geschlechtsorgane'],
    ],
  ],
  [
    ['back_spine', 'Rücken & Wirbelsäule'],
    [
      ['cervical_spine', 'Halswirbelsäule'],
      ['thoracic_spine', 'Brustwirbelsäule'],
      ['lumbar_spine', 'Lendenwirbelsäule'],
      ['sacrum', 'Kreuzbein & Steißbein'],
    ],
  ],
  [
    ['upper_limb', 'Arme & Hände', true],
    [
      ['shoulder', 'Schultern', true],
      ['arm', 'Arme', true],
      ['elbow', 'Ellenbogen', true],
      ['wrist', 'Handgelenke', true],
      ['hand', 'Hände', true],
    ],
  ],
  [
    ['lower_limb', 'Beine & Füße', true],
    [
      ['hip', 'Hüften', true],
      ['leg', 'Beine', true],
      ['knee', 'Knie', true],
      ['ankle', 'Sprunggelenke', true],
      ['foot', 'Füße', true],
    ],
  ],
  [['whole_body', 'Ganzkörper'], []],
]

export const CATALOG_REGIONS: string[] = CATALOG.map(([region]) => region[0])
export const CATALOG_AREAS: string[] = CATALOG.flatMap(([region, areas]) => [region[0], ...areas.map((area) => area[0])])

/** Members of the area group `ent` of the backend catalogue. */
const ENT = ['ear', 'nose_sinuses', 'throat_larynx'] as const

type Entries = Record<string, number | readonly [left: number, right: number]>

export function makeOverview(entries: Entries = {}, measurements: Record<string, number> = {}): BodyOverview {
  const values = (ids: readonly string[]) => ids.reduce((sum, areaId) => sum + (measurements[areaId] ?? 0), 0)
  const sides = (id: string): [number, number] => {
    const value = entries[id] ?? 0
    return typeof value === 'number' ? [0, 0] : [value[0], value[1]]
  }
  const total = (id: string): number => {
    const value = entries[id] ?? 0
    return typeof value === 'number' ? value : value[0] + value[1]
  }
  const regions = CATALOG.map(([[id, label, sided = false], areas]) => {
    const all = [id, ...areas.map((area) => area[0])]
    const row = (areaId: string, areaLabel: string, paired: boolean, count: number, left: number, right: number) => ({
      id: areaId,
      label: areaLabel,
      labelOne: ONE_OF_A_PAIR[areaId] ?? null,
      count,
      sided: paired,
      system: null,
      left: paired ? left : null,
      right: paired ? right : null,
      direct: total(areaId),
      directLeft: paired ? sides(areaId)[0] : null,
      directRight: paired ? sides(areaId)[1] : null,
      // A region row carries the values of its areas.
      measurements: areaId === id ? values(all) : values([areaId]),
    })
    const count = all.reduce((sum, areaId) => sum + total(areaId), 0)
    const left = all.reduce((sum, areaId) => sum + sides(areaId)[0], 0)
    const right = all.reduce((sum, areaId) => sum + sides(areaId)[1], 0)
    return {
      id,
      label,
      count,
      measurements: values(all),
      // Areas looked up together. The count is the sum of the members; fine for invented data.
      groups: id === 'head_neck' ? [{ id: 'ent', label: 'HNO: Hals, Nase, Ohren', count: ENT.reduce((sum, member) => sum + total(member), 0), measurements: values(ENT), members: [...ENT] }] : [],
      areas: [
        row(id, label, sided, count, left, right),
        ...areas.map(([areaId, areaLabel, paired = false]) => row(areaId, areaLabel, paired, total(areaId), ...sides(areaId))),
      ],
    }
  })
  return { regions, systems: [], unassigned: 0, total: regions.reduce((sum, region) => sum + region.count, 0) }
}
