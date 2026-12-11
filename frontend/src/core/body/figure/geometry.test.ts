import { describe, expect, it } from 'vitest'
import { FIGURE, OUTLINE, OUTLINE_HALF, sample, SPINE, vertebrae, VIEW_BOX, type Pt, type Shape } from './geometry'

/** Every coordinate pair of a path made of M, L and C commands. */
function points(path: string): Pt[] {
  const numbers = path.match(/-?\d+(?:\.\d+)?/g)!.map(Number)
  return Array.from({ length: numbers.length / 2 }, (_, i): Pt => [numbers[2 * i], numbers[2 * i + 1]])
}

/**
 * Bounding box of a path made of absolute M, L, H, V, C, Q and Z commands. Control points count as well, so the
 * box is never too small.
 */
function extent(path: string) {
  const xs: number[] = []
  const ys: number[] = []
  let x = 0
  let y = 0
  for (const [, command, rest] of path.matchAll(/([MLHVCQZ])([^MLHVCQZ]*)/g)) {
    const numbers = (rest.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number)
    for (let i = 0; i < numbers.length; i += command === 'H' || command === 'V' ? 1 : 2) {
      if (command !== 'V') x = numbers[i]
      if (command === 'V') y = numbers[i]
      else if (command !== 'H') y = numbers[i + 1]
      xs.push(x)
      ys.push(y)
    }
  }
  return { left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys) }
}

/** Everything a shape paints. */
const painted = (shape: Shape) => extent([shape.under, shape.d, shape.over, shape.detail].filter(Boolean).join(''))
const closedParts = (path: string | undefined) => path?.match(/Z/g)?.length ?? 0

const allShapes = (): Array<[string, Shape]> =>
  (['front', 'back'] as const).flatMap((view) =>
    (['surface', 'organs', 'head'] as const).flatMap((layer) =>
      Object.entries(FIGURE[view][layer]).map(([key, shape]): [string, Shape] => [`${view}.${layer}.${key}`, shape]),
    ),
  )

describe('body figure geometry', () => {
  it('mirrors one half of the outline exactly', () => {
    const half = sample(OUTLINE_HALF)
    expect(half[0]).toEqual([0, 0])
    expect(half[half.length - 1][0]).toBe(0)
    expect(Math.min(...half.map(([x]) => x))).toBeGreaterThanOrEqual(0)

    const all = points(OUTLINE)
    const keys = new Set(all.map(([x, y]) => `${x} ${y}`))
    expect(OUTLINE.endsWith('Z')).toBe(true)
    for (const [x, y] of all) expect(keys.has(`${-x || 0} ${y}`), `mirror of ${x} ${y}`).toBe(true)
  })

  it('follows the 8-head canon', () => {
    const half = sample(OUTLINE_HALF, 16)
    const widthBetween = (from: number, to: number) => Math.max(...half.filter(([, y]) => y >= from && y <= to).map(([x]) => x))
    const crotch = half[half.length - 1][1]
    const ground = Math.max(...half.map(([, y]) => y))
    expect(crotch).toBeCloseTo(400, -1)
    expect(ground).toBeGreaterThan(795)
    expect(ground).toBeLessThan(808)
    // Head about three quarters as wide as it is tall, shoulders about two head lengths wide.
    expect(2 * widthBetween(0, 100)).toBeGreaterThan(70)
    expect(2 * widthBetween(0, 100)).toBeLessThan(90)
    expect(2 * widthBetween(150, 200)).toBeGreaterThan(190)
    expect(2 * widthBetween(150, 200)).toBeLessThan(215)
    // Fingertips at mid-thigh.
    const fingertips = Math.max(...half.filter(([x]) => x > 120).map(([, y]) => y))
    expect(fingertips).toBeGreaterThan(465)
    expect(fingertips).toBeLessThan(500)
  })

  it('gives every shape a closed path, markers inside the drawing and a sane tap target', () => {
    const [x, y, width, height] = VIEW_BOX.full
    for (const [key, shape] of allShapes()) {
      expect(shape.d, key).toMatch(/^M[-\d]/)
      expect(shape.d.endsWith('Z'), key).toBe(true)
      expect(shape.d, key).not.toMatch(/NaN|Infinity|undefined/)
      if (!shape.inert) expect(shape.anchors.length, key).toBeGreaterThan(0)
      for (const [ax, ay] of shape.anchors) {
        expect(ax, key).toBeGreaterThan(x)
        expect(ax, key).toBeLessThan(x + width)
        expect(ay, key).toBeGreaterThan(y)
        expect(ay, key).toBeLessThan(y + height)
      }
      if (shape.hit) {
        expect(shape.hit[2], key).toBeGreaterThan(0)
        expect(shape.hit[3], key).toBeGreaterThan(0)
      }
    }
  })

  it('pairs left and right body-surface shapes as exact mirror images', () => {
    for (const view of ['front', 'back'] as const) {
      const shapes = FIGURE[view].surface
      const lefts = Object.keys(shapes).filter((key) => key.endsWith(':left'))
      expect(lefts).toHaveLength(11 - (view === 'back' ? 1 : 0))
      for (const key of lefts) {
        const right = shapes[key.replace(':left', ':right')]
        expect(right, key).toBeDefined()
        expect(points(shapes[key].d)).toEqual(points(right.d).map(([x, y]) => [-x || 0, y]))
        expect(shapes[key].anchors).toEqual(right.anchors.map(([x, y]) => [-x, y]))
      }
    }
  })

  it('keeps the organs layer inside its trunk detail, with the same aspect ratio as the full figure', () => {
    expect(VIEW_BOX.torso[2] / VIEW_BOX.torso[3]).toBeCloseTo(VIEW_BOX.full[2] / VIEW_BOX.full[3], 3)
    const [x, y, width, height] = VIEW_BOX.torso
    for (const view of ['front', 'back'] as const) {
      for (const [key, shape] of Object.entries(FIGURE[view].organs)) {
        for (const [ax, ay] of shape.anchors) {
          expect(ax > x && ax < x + width && ay > y && ay < y + height, `${view} ${key}`).toBe(true)
        }
      }
    }
  })

  it('draws head and neck as a magnified plate with every part of the catalogue region inside the picture', () => {
    const plate = FIGURE.front.head
    expect(Object.keys(plate).sort()).toEqual([
      'brain', 'ear:left', 'ear:right', 'eye:left', 'eye:right', 'head', 'larynx', 'mouth', 'neck', 'nose', 'thyroid', 'windpipe',
    ])
    // There is no detail plate from behind.
    expect(FIGURE.back.head).toEqual({})
    expect(FIGURE.back.headHints).toEqual([])

    // The picture: the whole head, down to the collarbones, about three times the scale of the full figure.
    const [x, y, width, height] = VIEW_BOX.head
    expect(VIEW_BOX.full[2] / width).toBeGreaterThan(2.9)
    expect(x).toBe(-width / 2)
    expect(y).toBeLessThan(0)
    expect(y + height).toBeGreaterThan(145)
    const head = sample(OUTLINE_HALF, 16).filter(([, py]) => py <= 100)
    expect(Math.max(...head.map(([px]) => px))).toBeLessThan(x + width)

    for (const [key, shape] of Object.entries(plate)) {
      // Only the body surface is cut to the silhouette; a structure is a complete drawing inside the picture.
      expect(shape.clipped, key).toBe(key === 'head' || key === 'neck')
      const box = painted(shape)
      if (!shape.clipped && key !== 'windpipe') {
        expect(box.left, key).toBeGreaterThan(x)
        expect(box.right, key).toBeLessThan(x + width)
        expect(box.top, key).toBeGreaterThan(y)
        expect(box.bottom, key).toBeLessThan(y + height)
      }
      for (const [ax, ay] of shape.anchors) {
        expect(ax > x && ax < x + width && ay > y && ay < y + height, `${key} marker in the picture`).toBe(true)
        expect(ax >= box.left && ax <= box.right && ay >= box.top && ay <= box.bottom, `${key} marker on its part`).toBe(true)
        // The enlarged tap target of a small part covers its marker.
        if (shape.hit) expect(((ax - shape.hit[0]) / shape.hit[2]) ** 2 + ((ay - shape.hit[1]) / shape.hit[3]) ** 2, key).toBeLessThan(1)
      }
    }
    // The windpipe is drawn but is not a part of its own. Like the neck it runs on below the picture, so no cut
    // edge shows.
    expect(plate.windpipe).toMatchObject({ inert: true, anchors: [] })
    expect(painted(plate.windpipe).bottom).toBeGreaterThan(y + height)
    expect(painted(plate.neck).bottom).toBeGreaterThan(y + height)
    for (const key of ['eye:left', 'eye:right', 'ear:left', 'ear:right', 'nose', 'mouth', 'larynx', 'thyroid']) expect(plate[key].hit, key).toBeDefined()
  })

  it('pairs eyes and ears as mirror images and keeps the structures of the midline symmetric', () => {
    const plate = FIGURE.front.head
    for (const part of ['eye', 'ear']) {
      const left = plate[`${part}:left`]
      const right = plate[`${part}:right`]
      const [a, b] = [painted(left), painted(right)]
      expect(a.right, part).toBeLessThan(0)
      expect([-a.right, -a.left, a.top, a.bottom], part).toEqual([b.left, b.right, b.top, b.bottom])
      expect(left.anchors, part).toEqual(right.anchors.map(([ax, ay]) => [-ax, ay]))
      expect(left.hit, part).toEqual([-right.hit![0], right.hit![1], right.hit![2], right.hit![3]])
    }
    for (const key of ['brain', 'nose', 'mouth', 'larynx', 'thyroid', 'windpipe']) {
      const box = painted(plate[key])
      expect(box.left, key).toBeCloseTo(-box.right, 6)
      for (const [ax] of plate[key].anchors) expect(ax, key).toBe(0)
    }
  })

  it('arranges the head the way an atlas does: brain, orbits, sinuses, teeth, larynx, thyroid', () => {
    const plate = FIGURE.front.head
    const at = (key: string) => plate[key].anchors[0]
    const box = (key: string) => painted(plate[key])
    // From the crown down to the collarbones.
    const down = ['brain', 'eye:left', 'nose', 'mouth', 'larynx', 'thyroid'].map((key) => at(key)[1])
    expect(down).toEqual([...down].sort((a, b) => a - b))
    expect(box('brain').bottom).toBeLessThan(box('eye:left').top)
    expect(box('mouth').bottom).toBeLessThan(box('larynx').top)
    expect(box('larynx').top).toBeLessThan(box('thyroid').top)
    expect(box('windpipe').bottom).toBeGreaterThan(box('thyroid').bottom)
    // The ears sit outside the orbits, level with eyes and nose.
    expect(Math.abs(at('ear:right')[0])).toBeGreaterThan(box('eye:right').right)
    expect(at('ear:right')[1]).toBeGreaterThan(box('eye:right').top)
    expect(at('ear:right')[1]).toBeLessThan(box('nose').bottom)

    // Nose and sinuses: two nasal passages, the maxillary sinuses beside them and the frontal sinuses above.
    expect(closedParts(plate.nose.d)).toBe(6)
    expect(box('nose').top).toBeLessThan(box('eye:left').top)
    expect(box('nose').right).toBeGreaterThan(box('eye:right').left)
    // Orbit with its globe.
    expect(plate['eye:left']).toMatchObject({ hollow: true })
    expect(closedParts(plate['eye:left'].over)).toBe(1)
    // Jaw with a closed dental arch inside it, in hairlines (no filled crowns): ten teeth above and ten below
    // that meet on one level line and get shorter towards the sides.
    expect(plate.mouth).toMatchObject({ hollow: true })
    expect(plate.mouth.over).toBeUndefined()
    const crowns = plate.mouth.detail!.split('Z').filter(Boolean).map(extent)
    expect(crowns).toHaveLength(20)
    const teeth = extent(plate.mouth.detail!)
    const jaw = extent(plate.mouth.d)
    expect(teeth.left > jaw.left && teeth.right < jaw.right && teeth.top > jaw.top && teeth.bottom < jaw.bottom).toBe(true)
    const [upper, lower] = [crowns.slice(0, 10), crowns.slice(10)]
    const bite = at('mouth')[1]
    for (const crown of upper) expect(crown.bottom).toBeCloseTo(bite - 0.2, 5)
    for (const crown of lower) expect(crown.top).toBeCloseTo(bite + 0.2, 5)
    const height = (crown: (typeof crowns)[number]) => crown.bottom - crown.top
    expect(height(upper[0])).toBeGreaterThan(height(upper[8]) + 1)
    expect(height(lower[0])).toBeGreaterThan(height(lower[8]) + 0.8)
    // The marker of the neck lies beside larynx and thyroid, not on them.
    expect(Math.abs(at('neck')[0])).toBeGreaterThan(box('thyroid').right)
    // Larynx: thyroid cartilage, hyoid bone above it, cricoid cartilage below.
    expect(closedParts(plate.larynx.d)).toBe(3)
  })

  it('draws the spine as 7 cervical, 12 thoracic and 5 lumbar vertebrae in one column', () => {
    expect(vertebrae(SPINE.cervical)).toHaveLength(7)
    expect(vertebrae(SPINE.thoracic)).toHaveLength(12)
    expect(vertebrae(SPINE.lumbar)).toHaveLength(5)
    const column = [SPINE.cervical, SPINE.thoracic, SPINE.lumbar].flatMap(vertebrae)
    column.slice(1).forEach((block, i) => {
      const above = column[i]
      expect(block.top).toBeGreaterThan(above.top + above.height)
      expect(block.width).toBeGreaterThanOrEqual(above.width)
    })
    for (const key of ['cervical', 'thoracic', 'lumbar', 'sacrum']) {
      expect(FIGURE.back.surface[key].detail, key).toBeTruthy()
      expect(FIGURE.back.organs[key].detail, key).toBeTruthy()
    }
  })

  it('places the organs on the correct side of the front view (the person’s right is the viewer’s left)', () => {
    const x = (key: string) => FIGURE.front.organs[key].anchors[0][0]
    expect(x('liver')).toBeLessThan(0)
    expect(x('gallbladder')).toBeLessThan(0)
    expect(x('heart')).toBeGreaterThan(0)
    expect(x('stomach')).toBeGreaterThan(0)
    expect(x('spleen')).toBeGreaterThan(0)
    expect(x('bladder')).toBe(0)
    expect(x('kidney:left')).toBeLessThan(0)
    expect(x('kidney:right')).toBeGreaterThan(0)
  })
})
