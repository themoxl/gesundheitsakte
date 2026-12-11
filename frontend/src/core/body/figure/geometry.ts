/**
 * Geometry of the body figure. Pure data and maths, no React, no DOM.
 *
 * Units: one head height = 100. The figure is 800 tall (classic 8-head canon: chin 100, nipples 200,
 * navel just below 300, crotch 400, knees about 575, ground 800). x = 0 is the centre line, y = 0 the top
 * of the head. "left" and "right" in this file always mean the VIEWER's left (x < 0) and right (x > 0);
 * `zones.ts` translates that into the person's side per view.
 *
 * Construction:
 *  - One half of the outline is a list of nodes from the top of the head to the crotch. A spline turns the
 *    nodes into cubic Bézier segments (smooth unless a node is marked as a corner); the other half is the
 *    exact mirror image.
 *  - Zones are regions between shared cut curves. A region may reach beyond the body: it is always drawn
 *    clipped to the outline (`clipPath`), so zone borders follow the contour exactly and neighbours share
 *    their boundary curve without slivers.
 */

export type Pt = readonly [number, number]

/**
 * `c`: corner (tangent breaks here). `k`: handle length as a share of the chord. `a`: tangent angle in degrees,
 * or `[in, out]` for a cusp that arrives in one direction and leaves in another (between two fingertips).
 */
interface NodeOpt {
  c?: boolean
  k?: number
  a?: number | readonly [number, number]
}
type Node = readonly [number, number, NodeOpt?]

/** A chain of cubic Bézier segments: `ctrl[i]` holds the two control points between `nodes[i]` and `nodes[i + 1]`. */
export interface Curve {
  nodes: Pt[]
  ctrl: Array<readonly [Pt, Pt]>
}

type Part = Curve | Pt

export type ViewId = 'front' | 'back'
export type ViewerSide = 'left' | 'right'

export interface Shape {
  /** Closed path in figure units. Surface shapes must be clipped to the outline when drawn. */
  d: string
  /** Where the "has entries" markers sit. */
  anchors: Pt[]
  /** Hairlines that belong to the shape (lung fissures, vertebrae …), drawn on top of its fill. */
  detail?: string
  /** Enlarged tap target for small shapes, as `[cx, cy, rx, ry]`. */
  hit?: readonly [number, number, number, number]
  /** Surface shapes are clipped to the outline; organ shapes are complete on their own. */
  clipped: boolean
  /** Lies behind other organs (kidneys in the front view): drawn dashed and translucent; the organs in front win a tap. */
  behind?: boolean
  /** Filled parts drawn beneath the shape (the great vessels of the heart). */
  under?: string
  /** Filled parts drawn on top of the shape (the teeth in front of the jaw, the globe in its socket). */
  over?: string
  /** Drawn as an outline only until it is marked or pointed at: bone around the parts that matter. */
  hollow?: boolean
  /** Neutral fill step of an organ, 1 (quiet) to 3 (strong), so neighbours stay apart without colour. */
  tone?: 1 | 2 | 3
  /** Drawn but not tappable (windpipe). */
  inert?: boolean
}

// ---------------------------------------------------------------------------------------------------------
// Small vector and curve toolkit
// ---------------------------------------------------------------------------------------------------------

const sub = (a: Pt, b: Pt): Pt => [a[0] - b[0], a[1] - b[1]]
const len = (a: Pt): number => Math.hypot(a[0], a[1])
const unit = (a: Pt): Pt => {
  const l = len(a) || 1
  return [a[0] / l, a[1] / l]
}
const mx = (p: Pt): Pt => [-p[0], p[1]]
const isCurve = (part: Part): part is Curve => !Array.isArray(part)

/**
 * Smooth curve through the nodes. The tangent at a node weights the two neighbouring chords by the length of
 * the opposite one (non-uniform Catmull-Rom), so uneven spacing does not make the curve overshoot. Corner
 * nodes and the ends of an open curve aim their handles straight at the neighbour.
 */
function spline(input: readonly Node[], closed = false): Curve {
  const n = input.length
  const pts = input.map(([x, y]): Pt => [x, y])
  const at = (i: number) => pts[(i + n) % n]
  const ins: Pt[] = []
  const outs: Pt[] = []
  for (let i = 0; i < n; i += 1) {
    const p = pts[i]
    const opt = input[i][2] ?? {}
    const prev = closed || i > 0 ? at(i - 1) : null
    const next = closed || i < n - 1 ? at(i + 1) : null
    const d0 = prev ? len(sub(p, prev)) : 0
    const d1 = next ? len(sub(next, p)) : 0
    const u0 = prev ? unit(sub(p, prev)) : null
    const u1 = next ? unit(sub(next, p)) : null
    let tin: Pt
    let tout: Pt
    if (opt.a !== undefined) {
      const [first, second] = typeof opt.a === 'number' ? [opt.a, opt.a] : opt.a
      tin = [Math.cos((first * Math.PI) / 180), Math.sin((first * Math.PI) / 180)]
      tout = [Math.cos((second * Math.PI) / 180), Math.sin((second * Math.PI) / 180)]
    } else if (opt.c || !u0 || !u1) {
      tin = u0 ?? u1 ?? [1, 0]
      tout = u1 ?? u0 ?? [1, 0]
    } else {
      tin = tout = unit([u0[0] * d1 + u1[0] * d0, u0[1] * d1 + u1[1] * d0])
    }
    const k = opt.k ?? 1 / 3
    ins.push([p[0] - tin[0] * d0 * k, p[1] - tin[1] * d0 * k])
    outs.push([p[0] + tout[0] * d1 * k, p[1] + tout[1] * d1 * k])
  }
  const segments = closed ? n : n - 1
  const ctrl: Array<readonly [Pt, Pt]> = []
  for (let i = 0; i < segments; i += 1) ctrl.push([outs[i], ins[(i + 1) % n]])
  return { nodes: closed ? [...pts, pts[0]] : pts, ctrl }
}

const mirror = (curve: Curve): Curve => ({
  nodes: curve.nodes.map(mx),
  ctrl: curve.ctrl.map(([a, b]) => [mx(a), mx(b)] as const),
})

const reverse = (curve: Curve): Curve => ({
  nodes: [...curve.nodes].reverse(),
  ctrl: [...curve.ctrl].reverse().map(([a, b]) => [b, a] as const),
})

/** The part of a curve between two of its nodes (by index). */
const slice = (curve: Curve, from: number, to: number): Curve => ({
  nodes: curve.nodes.slice(from, to + 1),
  ctrl: curve.ctrl.slice(from, to),
})

/** Two decimals, rounded away from zero so that mirrored coordinates stay exact mirror images. */
const num = (value: number): string => String((Math.sign(value) * Math.round(Math.abs(value) * 100)) / 100 || 0)
const pt = (p: Pt): string => `${num(p[0])} ${num(p[1])}`
const same = (a: Pt, b: Pt): boolean => Math.abs(a[0] - b[0]) < 0.005 && Math.abs(a[1] - b[1]) < 0.005

function trace(parts: readonly Part[], close: boolean): string {
  const out: string[] = []
  let last: Pt | null = null
  for (const part of parts) {
    const start = isCurve(part) ? part.nodes[0] : part
    if (!last) out.push(`M${pt(start)}`)
    else if (!same(last, start)) out.push(`L${pt(start)}`)
    last = start
    if (isCurve(part)) {
      part.ctrl.forEach(([a, b], i) => out.push(`C${pt(a)} ${pt(b)} ${pt(part.nodes[i + 1])}`))
      last = part.nodes[part.nodes.length - 1]
    }
  }
  return out.join('') + (close ? 'Z' : '')
}

/** Closed path through curves and points; gaps between parts become straight lines. */
const area = (...parts: Part[]): string => trace(parts, true)
/** Open path (a hairline). */
const line = (...parts: Part[]): string => trace(parts, false)
const flip = (parts: readonly Part[]): Part[] => parts.map((part) => (isCurve(part) ? mirror(part) : mx(part)))
const flipPts = (points: readonly Pt[]): Pt[] => points.map(mx)
/** The mirrored side of a boundary, walked back in the opposite direction (to close a symmetric region). */
const wayBack = (curves: readonly Curve[]): Curve[] => curves.map((curve) => reverse(mirror(curve))).reverse()

/** Points along a curve (for tests and for tube outlines). */
export function sample(curve: Curve, perSegment = 8): Pt[] {
  const out: Pt[] = [curve.nodes[0]]
  curve.ctrl.forEach(([a, b], i) => {
    const p0 = curve.nodes[i]
    const p1 = curve.nodes[i + 1]
    for (let step = 1; step <= perSegment; step += 1) {
      const t = step / perSegment
      const m = 1 - t
      out.push([
        m * m * m * p0[0] + 3 * m * m * t * a[0] + 3 * m * t * t * b[0] + t * t * t * p1[0],
        m * m * m * p0[1] + 3 * m * m * t * a[1] + 3 * m * t * t * b[1] + t * t * t * p1[1],
      ])
    }
  })
  return out
}

// ---------------------------------------------------------------------------------------------------------
// The outline: viewer's right half, from the top of the head to the crotch
// ---------------------------------------------------------------------------------------------------------

/** Limb axes. The arm hangs about 11° away from the body, the forearm a little more (carrying angle). */
const SHOULDER: Pt = [78, 158]
const ELBOW: Pt = [106, 300]
const WRIST: Pt = [133, 400]

/** A point beside an axis: `t` along it (0 … 1), `w` to the outside (negative = towards the body). */
function beside(from: Pt, to: Pt, t: number, w: number): Pt {
  const dir = unit(sub(to, from))
  return [from[0] + (to[0] - from[0]) * t + dir[1] * w, from[1] + (to[1] - from[1]) * t - dir[0] * w]
}
const upperArm = (t: number, w: number): Pt => beside(SHOULDER, ELBOW, t, w)
const forearm = (t: number, w: number): Pt => beside(ELBOW, WRIST, t, w)
/** Hand coordinates: `u` from the wrist towards the fingertips, `v` towards the thumb (palm faces forward). */
const HAND_DIR: Pt = [0.22, 0.9755]
const hand = (u: number, v: number): Pt => [
  WRIST[0] + HAND_DIR[0] * u + HAND_DIR[1] * v,
  WRIST[1] + HAND_DIR[1] * u - HAND_DIR[0] * v,
]

/** A direction in hand coordinates as an angle of the figure (fingers and thumb need exact, parallel sides). */
const handAngle = (du: number, dv: number): number => {
  const x = HAND_DIR[0] * du + HAND_DIR[1] * dv
  const y = HAND_DIR[1] * du - HAND_DIR[0] * dv
  return (Math.atan2(y, x) * 180) / Math.PI
}
const along = (du: number, dv: number): NodeOpt => ({ a: handAngle(du, dv), k: 0.38 })
const TIPWARD = along(1, 0)
const ACROSS = along(0, -1)
const PALMWARD = along(-1, 0)
/** Where two fingertips meet: down the side of the longer finger, up into the tip of the shorter one (or back). */
const BETWEEN_FINGERS: NodeOpt = { a: [handAngle(-1, 0), handAngle(1, 0)], k: 0.38 }
/** The thumb leaves the side of the palm a third of the way down, about 36° outwards. */
const THUMB: Pt = [0.809, 0.588]

const corner: NodeOpt = { c: true }
const node = (p: Pt, opt?: NodeOpt): Node => [p[0], p[1], opt]

const HALF_OUTLINE: Node[] = [
  // Skull
  [0, 0, { a: 0 }],
  [21, 5.5],
  [33.4, 21],
  [37.2, 40],
  // Ear
  [37, 47.4, corner],
  [39.7, 45.9],
  [42.2, 49.6],
  [42.3, 58],
  [40, 66],
  [37.2, 70.4],
  [34.8, 70.6, corner],
  // Jaw, neck
  [32.9, 78],
  [29.4, 85.4],
  [24.5, 91, corner],
  [22.2, 100],
  [22.5, 110],
  [26.6, 119.5],
  // Trapezius, shoulder
  [39, 126.4],
  [58, 132],
  [76, 137.4],
  [89.5, 144.8],
  [97.6, 155.4],
  node(upperArm(0.11, 21.4)),
  node(upperArm(0.23, 20.5)),
  node(upperArm(0.38, 17)),
  node(upperArm(0.55, 18.2)),
  node(upperArm(0.72, 16.6)),
  node(upperArm(0.88, 14.8)),
  node(upperArm(1, 15.8)),
  // Forearm, outer side
  node(forearm(0.14, 18.8)),
  node(forearm(0.3, 18.2)),
  node(forearm(0.55, 14.6)),
  node(forearm(0.8, 11.7)),
  node(hand(0, 11)),
  // Hand, palm forward. Palm and fingers are each about half its length. The thumb starts at the side of the
  // palm and ends near the knuckles; the four fingers lie together, only their rounded tips stand apart.
  node(hand(7, 13.4)),
  node(hand(13.9, 15.6)),
  node(hand(24.8, 23.3)),
  node(hand(35.67, 31.2), along(THUMB[0], THUMB[1])),
  node(hand(42.1, 30.55), along(THUMB[1], -THUMB[0])),
  node(hand(40.73, 24.25), along(-THUMB[0], -THUMB[1])),
  node(hand(33.2, 18.8), corner),
  node(hand(46, 19.1)),
  node(hand(62, 19.3)),
  node(hand(74, 18.9), TIPWARD),
  node(hand(78.5, 14.4), ACROSS),
  node(hand(74.1, 9.9), BETWEEN_FINGERS),
  node(hand(80.5, 9.8), TIPWARD),
  node(hand(85, 5.2), ACROSS),
  node(hand(80.5, 0.6), PALMWARD),
  node(hand(76.1, 0.6), BETWEEN_FINGERS),
  node(hand(80.6, -4), ACROSS),
  node(hand(76.1, -8.6), PALMWARD),
  node(hand(64.1, -8.6), BETWEEN_FINGERS),
  node(hand(68.6, -13.2), ACROSS),
  node(hand(64.1, -17.8), PALMWARD),
  node(hand(54, -18.8)),
  node(hand(43, -19)),
  node(hand(22, -17)),
  node(hand(0, -11)),
  // Forearm and upper arm, inner side, up to the armpit
  node(forearm(0.8, -11.6)),
  node(forearm(0.55, -14.2)),
  node(forearm(0.3, -17.6)),
  node(forearm(0.14, -18)),
  node(upperArm(1, -15.6)),
  node(upperArm(0.88, -14.6)),
  node(upperArm(0.7, -16.6)),
  node(upperArm(0.5, -18.4)),
  node(upperArm(0.36, -17.6)),
  [69.2, 201, corner],
  // Flank, waist, hip
  [68, 222],
  [65.6, 245],
  [62.2, 268],
  [59.6, 290],
  [60.4, 308],
  [64.8, 328],
  [70.2, 352],
  [73.8, 378],
  [75, 402],
  // Thigh, knee, calf, outer side
  [74.4, 430],
  [71.4, 475],
  [66.2, 525],
  [60.5, 560],
  [59, 578],
  [59.4, 596],
  [62.8, 624],
  [61.6, 654],
  [57, 690],
  [51, 722],
  [46.8, 746],
  [45.4, 757],
  [47.6, 767.5],
  // Foot: seen from the front and turned out a little. It widens to the toes; five shallow tips, the big toe
  // on the inside is the largest and reaches furthest.
  [51, 779],
  [56.4, 787.6],
  [60.6, 794],
  [61.6, 798.4],
  [57.6, 801.8],
  [54, 801, corner],
  [51, 803.2],
  [48, 802.4, corner],
  [44.8, 804.4],
  [41.6, 803.4, corner],
  [38, 805.2],
  [34.6, 803.8, corner],
  [29.2, 805.6],
  [24.4, 802.6],
  [21.8, 796],
  [20.6, 786],
  [19.8, 775],
  [18.2, 762],
  [20, 751],
  // Calf (the inner belly is fuller and sits lower than the outer one), knee, thigh, up to the crotch
  [19.4, 738],
  [16.6, 712],
  [12, 680],
  [8.4, 650],
  [8.2, 630],
  [12.4, 602],
  [13.8, 580],
  [13, 560],
  [9.5, 520],
  [5.5, 470],
  [2.4, 430],
  [0, 400.5, corner],
]

export const OUTLINE_HALF: Curve = spline(HALF_OUTLINE)
/** The whole silhouette: the half above plus its mirror image. */
export const OUTLINE: string = area(OUTLINE_HALF, reverse(mirror(OUTLINE_HALF)))

/** Full figure and the trunk detail used by the organs layer, both with the same aspect ratio. */
export const VIEW_BOX = {
  full: [-190, -16, 380, 836],
  torso: [-106.82, -14, 213.64, 470],
  /**
   * Head and neck down to the collarbones, about four times the scale of the full figure. The band above the
   * head leaves room for a control on the plate.
   */
  head: [-64, -20, 128, 172],
} as const
export const GROUND_Y = 807

// ---------------------------------------------------------------------------------------------------------
// Cut curves shared by neighbouring zones (viewer's right side unless they span the body)
// ---------------------------------------------------------------------------------------------------------

/** Around the shoulder joint, from above the shoulder down to the armpit. */
const SHOULDER_CUT = spline([[66, 104], [63.5, 131], [61, 143], [60.5, 160], [63, 183], [69.2, 201]])
/** Down the gap between arm and trunk, then between hand and thigh. Arm and trunk cuts end on its nodes. */
const GAP = spline([
  [69.2, 201],
  [70.6, 224],
  [71.5, 250],
  [73.5, 285],
  [79, 325],
  [88, 356],
  [97, 390],
  [99.5, 415],
  [100, 448],
  [100, 500],
])
/** Under the jaw (front) and along the base of the skull (back). Both pass through the corner of the outline. */
const JAW_CUT = spline([[-46, 86], [-24.5, 91], [-13, 98], [0, 101], [13, 98], [24.5, 91], [46, 86]])
const NAPE_CUT = spline([[-46, 86], [-24.5, 91], [-12, 94], [0, 95], [12, 94], [24.5, 91], [46, 86]])
/** Along the collarbones. */
const COLLAR_CUT = spline([[-61, 143], [-30, 142.5], [-7, 139.5], [0, 136.5], [7, 139.5], [30, 142.5], [61, 143]])
/** Along the lower edge of the rib cage. */
const COSTAL_CUT = spline([
  [-73.5, 285],
  [-58, 280.5],
  [-42, 273],
  [-22, 258.5],
  [-7, 248],
  [0, 245.5],
  [7, 248],
  [22, 258.5],
  [42, 273],
  [58, 280.5],
  [73.5, 285],
])
/** Below the navel, from flank to flank. */
const BELT_CUT = spline([
  [-79, 325],
  [-64, 326.5],
  [-46, 336],
  [-24, 345],
  [0, 348.5],
  [24, 345],
  [46, 336],
  [64, 326.5],
  [79, 325],
])
/**
 * Groin crease, from the crotch up to the front tip of the hip bone where it meets the belt. It is drawn as a
 * hairline and is the border itself: pelvis above, hip cap and thigh below.
 */
const GROIN_CUT = spline([[0, 400.5], [13, 393.2], [27, 381], [40, 363.5], [52, 346], [59, 335.5], [64, 326.5]])
/**
 * Lower edge of the hip cap in the front view. It leaves the groin crease at a wide angle, so neither the cap
 * nor the thigh ends in a thin point, rounds the joint and runs out across the top of the thigh.
 */
const HIP_FRONT = spline([[40, 363.5], [45, 378], [48.6, 397], [54.6, 415], [65, 428.5], [79, 437], [100, 448]])
/** Buttock fold: lower edge of the pelvis and of the hip cap in the back view, the thigh starts below it. */
const GLUTEAL_CUT = spline([[0, 400.5], [14, 410], [33, 418], [51, 417], [64, 409.5], [78, 402], [97, 390]])
/** Inner edge of the hip cap in the back view: from the belt straight down onto the buttock fold, where it ends. */
const HIP_BACK = spline([[46, 336], [44, 357], [45.6, 380], [49, 401], [51, 417]])
/** Across the arm and the leg: bands and caps for the joints. */
const DELTOID_CUT = spline([[69.2, 201], [86, 211], [103, 207], [120, 196]])
const ELBOW_TOP = spline([[73.5, 285], [102, 279.5], [132, 272]])
const ELBOW_BOTTOM = spline([[79, 325], [111, 323.5], [142, 313]])
const WRIST_TOP = spline([[97, 390], [129, 388.5], [154, 379]])
const WRIST_BOTTOM = spline([[99.5, 415], [135, 410.5], [160, 399]])
const KNEE_TOP = spline([[0, 553], [36.5, 546], [80, 555]])
const KNEE_BOTTOM = spline([[0, 598], [36.5, 606], [80, 599]])
const ANKLE_TOP = spline([[0, 739], [32.5, 734], [70, 739]])
const ANKLE_BOTTOM = spline([[0, 771], [32.5, 776], [70, 771]])

// ---------------------------------------------------------------------------------------------------------
// Surface zones
// ---------------------------------------------------------------------------------------------------------

type ShapeMap = Record<string, Shape>

const surface = (d: string, anchors: Pt[], extra: Partial<Shape> = {}): Shape => ({ d, anchors, clipped: true, ...extra })

/**
 * A shape on the viewer's right and its mirror image on the left. `first` is the side that comes first in the
 * document: the person's right, which is the viewer's left in the front view.
 */
function pair(
  shapes: ShapeMap,
  first: ViewerSide,
  key: string,
  subpaths: Part[][],
  anchors: Pt[],
  hit?: readonly [number, number, number, number],
): void {
  const right = surface(subpaths.map((parts) => area(...parts)).join(''), anchors, { hit })
  const left = surface(subpaths.map((parts) => area(...flip(parts))).join(''), flipPts(anchors), {
    hit: hit && [-hit[0], hit[1], hit[2], hit[3]],
  })
  for (const side of first === 'left' ? (['left', 'right'] as const) : (['right', 'left'] as const)) {
    shapes[`${key}:${side}`] = side === 'left' ? left : right
  }
}

/** Arms and legs are the same in both views; hip cap and top of the thigh follow the groin or the buttock fold. */
function limbs(shapes: ShapeMap, first: ViewerSide, hip: Part[], thighTop: Part[]): void {
  pair(shapes, first, 'shoulder', [[SHOULDER_CUT, DELTOID_CUT, [128, 110], [66, 104]]], [[84, 168]])
  pair(
    shapes,
    first,
    'arm',
    [
      [DELTOID_CUT, ELBOW_TOP.nodes[2], reverse(ELBOW_TOP), reverse(slice(GAP, 0, 3))],
      [ELBOW_BOTTOM, WRIST_TOP.nodes[2], reverse(WRIST_TOP), reverse(slice(GAP, 4, 6))],
    ],
    [upperArm(0.56, 0), forearm(0.52, 0)],
  )
  pair(shapes, first, 'elbow', [[ELBOW_TOP, ELBOW_BOTTOM.nodes[2], reverse(ELBOW_BOTTOM), reverse(slice(GAP, 3, 4))]], [forearm(0.02, 0)], [
    108, 301, 27, 25,
  ])
  pair(shapes, first, 'wrist', [[WRIST_TOP, WRIST_BOTTOM.nodes[2], reverse(WRIST_BOTTOM), reverse(slice(GAP, 6, 7))]], [hand(-1, 0)], [
    134, 399, 25, 21,
  ])
  pair(shapes, first, 'hand', [[WRIST_BOTTOM, [192, 399], [192, 500], [100, 500], reverse(slice(GAP, 7, 9))]], [hand(28, 0)])
  pair(shapes, first, 'hip', [hip], [[61, 372]])
  pair(
    shapes,
    first,
    'leg',
    [
      [...thighTop, [100, 500], [80, 555], reverse(KNEE_TOP)],
      [KNEE_BOTTOM, [70, 739], reverse(ANKLE_TOP)],
    ],
    [[39, 482], [36, 668]],
  )
  pair(shapes, first, 'knee', [[KNEE_TOP, reverse(KNEE_BOTTOM)]], [[36.5, 576]])
  pair(shapes, first, 'ankle', [[ANKLE_TOP, reverse(ANKLE_BOTTOM)]], [[32.6, 755]], [32.6, 755, 27, 24])
  pair(shapes, first, 'foot', [[ANKLE_BOTTOM, [80, 771], [80, 818], [0, 818]]], [[40, 789]], [40, 789, 23, 19])
}

const TRUNK_SIDE_UPPER = [slice(SHOULDER_CUT, 2, 5), slice(GAP, 0, 3)]

function frontSurface(): ShapeMap {
  const shapes: ShapeMap = {}
  shapes.head = surface(area([-60, -20], [60, -20], reverse(JAW_CUT)), [[0, 38]])
  pair(shapes, 'left', 'ear', [[[37, 47.4], [54, 40], [54, 79], [34.8, 70.6]]], [[39.6, 58.5]], [49, 58.5, 15, 19])
  shapes.neck = surface(
    area(JAW_CUT, [66, 104], slice(SHOULDER_CUT, 0, 2), reverse(COLLAR_CUT), reverse(mirror(slice(SHOULDER_CUT, 0, 2))), [-66, 104]),
    [[0, 119]],
    { hit: [0, 118, 20, 14] },
  )
  shapes.chest = surface(
    area(COLLAR_CUT, ...TRUNK_SIDE_UPPER, reverse(COSTAL_CUT), ...wayBack(TRUNK_SIDE_UPPER)),
    [[0, 193]],
  )
  shapes.abdomen = surface(
    area(COSTAL_CUT, slice(GAP, 3, 4), reverse(BELT_CUT), reverse(mirror(slice(GAP, 3, 4)))),
    [[0, 287]],
  )
  // Pelvis: below the belt, between the two groin creases, down to the crotch.
  shapes.pelvis = surface(area(slice(BELT_CUT, 1, 7), reverse(GROIN_CUT), mirror(GROIN_CUT)), [[0, 372]])
  limbs(
    shapes,
    'left',
    // Hip cap: outside the upper half of the groin crease, from the hip bone down around the joint.
    [slice(GROIN_CUT, 3, 6), slice(BELT_CUT, 7, 8), slice(GAP, 4, 8), reverse(HIP_FRONT)],
    [slice(GROIN_CUT, 0, 3), HIP_FRONT],
  )
  return shapes
}

// --- Spine -----------------------------------------------------------------------------------------------

interface SpineSection {
  from: number
  to: number
  count: number
  width: readonly [number, number]
  /** How much taller the last vertebra is than the first. */
  growth: number
  /** How far the transverse processes stand out on either side. */
  wing: number
}

/** Seven cervical, twelve thoracic and five lumbar vertebrae; sacrum and coccyx follow below. */
export const SPINE: Record<'cervical' | 'thoracic' | 'lumbar', SpineSection> = {
  cervical: { from: 95.5, to: 137, count: 7, width: [10.5, 12.5], growth: 1.15, wing: 1.5 },
  thoracic: { from: 138.5, to: 265, count: 12, width: [12.5, 16], growth: 1.5, wing: 2.4 },
  lumbar: { from: 266.5, to: 339, count: 5, width: [17, 19], growth: 1.1, wing: 3.6 },
}
const DISC = 1.7

function roundRect(cx: number, top: number, width: number, height: number, radius: number): string {
  const r = Math.min(radius, height / 2, width / 2)
  const x0 = cx - width / 2
  const x1 = cx + width / 2
  const y1 = top + height
  return (
    `M${num(x0 + r)} ${num(top)}H${num(x1 - r)}Q${num(x1)} ${num(top)} ${num(x1)} ${num(top + r)}` +
    `V${num(y1 - r)}Q${num(x1)} ${num(y1)} ${num(x1 - r)} ${num(y1)}H${num(x0 + r)}` +
    `Q${num(x0)} ${num(y1)} ${num(x0)} ${num(y1 - r)}V${num(top + r)}Q${num(x0)} ${num(top)} ${num(x0 + r)} ${num(top)}Z`
  )
}

/** One rounded block per vertebra, growing in height and width down the column. */
export function vertebrae(section: SpineSection): Array<{ top: number; height: number; width: number }> {
  const weights = Array.from({ length: section.count }, (_, i) => 1 + ((section.growth - 1) * i) / (section.count - 1))
  const total = weights.reduce((sum, weight) => sum + weight, 0)
  const usable = section.to - section.from - DISC * (section.count - 1)
  let top = section.from
  return weights.map((weight, i) => {
    const height = (usable * weight) / total
    const width = section.width[0] + ((section.width[1] - section.width[0]) * i) / (section.count - 1)
    const block = { top, height, width }
    top += height + DISC
    return block
  })
}

/** A vertebra seen from behind: the body with a short transverse process on either side. */
function vertebra(top: number, width: number, height: number, wing: number): string {
  const r = Math.min(1.8, height / 3)
  const x = width / 2
  const bottom = top + height
  const wingTop = top + height * 0.24
  const wingBottom = top + height * 0.76
  const slant = Math.min(1, height * 0.12)
  const half = (sign: 1 | -1, from: number, to: number, first: number, second: number): string =>
    `V${num(first)}L${num(sign * (x + wing))} ${num(first + (to > from ? slant : -slant))}` +
    `V${num(second + (to > from ? -slant : slant))}L${num(sign * x)} ${num(second)}`
  return (
    `M${num(-x + r)} ${num(top)}H${num(x - r)}Q${num(x)} ${num(top)} ${num(x)} ${num(top + r)}` +
    half(1, top, bottom, wingTop, wingBottom) +
    `V${num(bottom - r)}Q${num(x)} ${num(bottom)} ${num(x - r)} ${num(bottom)}H${num(-x + r)}` +
    `Q${num(-x)} ${num(bottom)} ${num(-x)} ${num(bottom - r)}` +
    half(-1, bottom, top, wingBottom, wingTop) +
    `V${num(top + r)}Q${num(-x)} ${num(top)} ${num(-x + r)} ${num(top)}Z`
  )
}

const column = (section: SpineSection): string =>
  vertebrae(section)
    .map((block) => vertebra(block.top, block.width, block.height, section.wing))
    .join('')

/** Sacrum (a shield of five fused vertebrae) and the coccyx below it. */
const SACRUM_DETAIL =
  area(spline([[0, 340.6, { a: 0 }], [11.5, 341.6], [13.6, 347], [9.2, 363], [4.4, 375.5], [0, 377.6, { a: 180 }], [-4.4, 375.5], [-9.2, 363], [-13.6, 347], [-11.5, 341.6]], true)) +
  roundRect(0, 379.2, 5.8, 3.8, 1.5) +
  roundRect(0, 384.4, 4.2, 3.4, 1.3) +
  line([-9.4, 350.5], [9.4, 350.5]) +
  line([-7.2, 359], [7.2, 359]) +
  line([-5.2, 367], [5.2, 367])

/**
 * The tappable column around the spine. Its half width follows the vertebrae from section to section without a
 * step, so a tinted section reads as part of the column and not as a box behind it.
 */
const COLUMN_EDGE = { neck: 9.2, chest: 11.6, waist: 15, sacrum: 17 }
const taperedBand = (top: number, halfTop: number, bottom: number, halfBottom: number): string =>
  `M${num(-halfTop)} ${num(top)}H${num(halfTop)}L${num(halfBottom)} ${num(bottom)}H${num(-halfBottom)}Z`

function spineShapes(): ShapeMap {
  const neck = COLUMN_EDGE.neck
  const cervical =
    `M${num(-COLUMN_EDGE.chest)} 137.8L${num(-neck)} 98Q${num(-neck)} 93.6 ${num(-neck + 4)} 93.6H${num(neck - 4)}` +
    `Q${num(neck)} 93.6 ${num(neck)} 98L${num(COLUMN_EDGE.chest)} 137.8Z`
  // Sacrum and coccyx: their own outline plus a margin, closed at the top by the last lumbar vertebra.
  const sacrum = area(
    spline([
      [-COLUMN_EDGE.sacrum, 339.6, corner],
      [COLUMN_EDGE.sacrum, 339.6, corner],
      [17.4, 348],
      [13, 364],
      [8.2, 377],
      [6, 386],
      [0, 391.6, { a: 180 }],
      [-6, 386],
      [-8.2, 377],
      [-13, 364],
      [-17.4, 348],
    ], true),
  )
  return {
    cervical: surface(cervical, [[0, 116]], { detail: column(SPINE.cervical), hit: [0, 115, 22, 24] }),
    thoracic: surface(taperedBand(137.8, COLUMN_EDGE.chest, 265.8, COLUMN_EDGE.waist), [[0, 202]], {
      detail: column(SPINE.thoracic),
      hit: [0, 202, 20, 64],
    }),
    lumbar: surface(taperedBand(265.8, COLUMN_EDGE.waist, 339.6, COLUMN_EDGE.sacrum), [[0, 302.5]], {
      detail: column(SPINE.lumbar),
      hit: [0, 302.5, 22, 37],
    }),
    sacrum: surface(sacrum, [[0, 358.5]], { detail: SACRUM_DETAIL, hit: [0, 364, 21, 27] }),
  }
}

function backSurface(): ShapeMap {
  const shapes: ShapeMap = {}
  shapes.head = surface(area([-60, -20], [60, -20], reverse(NAPE_CUT)), [[0, 38]])
  const side = [SHOULDER_CUT, slice(GAP, 0, 4)]
  shapes.back = surface(
    area(NAPE_CUT, [66, 104], ...side, reverse(BELT_CUT), ...wayBack(side), [-66, 104]),
    [[-38, 222], [38, 222]],
  )
  // Pelvis from behind: both buttocks, from the belt down to the buttock fold, between the hip caps.
  const fold = slice(GLUTEAL_CUT, 0, 3)
  shapes.pelvis = surface(
    area(slice(BELT_CUT, 2, 6), HIP_BACK, reverse(fold), mirror(fold), reverse(mirror(HIP_BACK))),
    [[-27, 378], [27, 378]],
  )
  Object.assign(shapes, spineShapes())
  limbs(
    shapes,
    'right',
    // Hip cap: below the hip bone, outside the buttock, ending on the outer part of the fold.
    [slice(BELT_CUT, 6, 8), slice(GAP, 4, 6), reverse(slice(GLUTEAL_CUT, 3, 6)), reverse(HIP_BACK)],
    [GLUTEAL_CUT, slice(GAP, 6, 8)],
  )
  return shapes
}

// ---------------------------------------------------------------------------------------------------------
// Contour hints: the few hairlines that make the silhouette read as a body
// ---------------------------------------------------------------------------------------------------------

const both = (nodes: Node[], closed = false): string[] => {
  const curve = spline(nodes, closed)
  return closed ? [area(curve), area(mirror(curve))] : [line(curve), line(mirror(curve))]
}
/** Hairlines between the fingers, from where two tips meet up to the knuckles. */
const FINGER_GAPS: Array<readonly [Pt, Pt]> = [
  [hand(74.1, 9.9), hand(45, 9.6)],
  [hand(76.1, 0.6), hand(45, 0.4)],
  [hand(64.1, -8.6), hand(45, -9)],
]
const fingerLines = FINGER_GAPS.flatMap(([tip, knuckle]) => [line(tip, knuckle), line(mx(tip), mx(knuckle))])
/** One closed triangle per shoulder blade, and the ridge that runs on to the top of the shoulder. */
const SHOULDER_BLADES: string[] = [
  ...both(
    [[24.5, 163.5, { k: 0.22 }], [44, 159.6], [63.6, 162.6, { k: 0.2 }], [65.6, 170, { k: 0.25 }], [52, 201], [34, 236.5, { k: 0.18 }], [24.8, 212], [22.8, 186]],
    true,
  ),
  ...both([[23.4, 181.5], [46, 171], [71, 154]]),
]

// Each view has its own hints: nothing of the front (jaw, creases of the elbow) is repeated on the back.
const FRONT_HINTS: string[] = [
  line(slice(JAW_CUT, 1, 5)),
  // Collarbones, ending where the shoulder cap begins
  ...both([[7.5, 140.2], [26, 143.4], [45, 142.2], [59.6, 143]]),
  line(spline([[-5, 136.8], [0, 139.8], [5, 136.8]])),
  ...both([[19.5, 96], [14, 117], [5.5, 134.5]]),
  line(slice(COSTAL_CUT, 6, 9)),
  line(slice(COSTAL_CUT, 1, 4)),
  ...both([[25, 219.5], [37, 221], [52.5, 214.5], [64.2, 199.5]]),
  line([0, 150], [0, 233]),
  line([0, 258], [0, 302]),
  area(spline([[0, 308.2], [2.3, 312.2], [0, 316.2], [-2.3, 312.2]], true)),
  // Groin crease: the border between pelvis and leg itself
  line(slice(GROIN_CUT, 1, 5)),
  line(mirror(slice(GROIN_CUT, 1, 5))),
  ...both([[25.8, 564.5], [25.8, 574.5], [30, 583.2], [36.5, 586], [43, 583.2], [47.2, 574.5], [47.2, 564.5]]),
  ...both([[29.4, 559.6], [36.5, 557], [43.6, 559.6]]),
  ...both([[96.5, 299.5], [106, 303.6], [116.5, 298.6]]),
  ...fingerLines,
  // One line where the toes begin
  ...both([[25.6, 797.2], [37, 798.4], [49, 796.2], [59, 792.6]]),
]

const BACK_HINTS: string[] = [
  ...SHOULDER_BLADES,
  line([0, 390], [0, 400]),
  // Buttock fold: lower border of the pelvis zone, up to where the hip cap ends on it
  line(slice(GLUTEAL_CUT, 0, 4)),
  line(mirror(slice(GLUTEAL_CUT, 0, 4))),
  ...both([[26.5, 574.5], [36.5, 577], [46.5, 574.5]]),
  // Heel
  ...both([[26.4, 782], [27.4, 795], [33.2, 800.4], [39, 795], [40, 782]]),
  ...fingerLines,
]

// ---------------------------------------------------------------------------------------------------------
// Organs (front view: the person's right side is on the viewer's left)
// ---------------------------------------------------------------------------------------------------------

/** Evenly spaced points along a curve, with the unit tangent at each. */
function walk(curve: Curve, step: number): Array<{ p: Pt; t: Pt; s: number }> {
  const fine = sample(curve, 24)
  const out: Array<{ p: Pt; t: Pt; s: number }> = []
  let travelled = 0
  let next = 0
  for (let i = 1; i < fine.length; i += 1) {
    const a = fine[i - 1]
    const b = fine[i]
    const d = len(sub(b, a))
    const t = unit(sub(b, a))
    while (next <= travelled + d) {
      const f = d ? (next - travelled) / d : 0
      out.push({ p: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], t, s: next })
      next += step
    }
    travelled += d
  }
  const last = fine[fine.length - 1]
  out.push({ p: last, t: out[out.length - 1].t, s: travelled })
  return out
}

/** Outline of a tube around a centre line. The half width may vary along it (the pouches of the colon). */
function tube(centre: Curve, halfWidth: number | ((s: number) => number), roundEnds = true): string {
  const width = typeof halfWidth === 'number' ? () => halfWidth : halfWidth
  const steps = walk(centre, 1)
  const leftSide: Pt[] = []
  const rightSide: Pt[] = []
  for (const { p, t, s } of steps) {
    const w = width(s)
    leftSide.push([p[0] + t[1] * w, p[1] - t[0] * w])
    rightSide.push([p[0] - t[1] * w, p[1] + t[0] * w])
  }
  const cap = (at: { p: Pt; t: Pt; s: number }, forward: boolean): Pt[] => {
    if (!roundEnds) return []
    const w = width(at.s)
    const base = Math.atan2(at.t[1], at.t[0]) + (forward ? -Math.PI / 2 : Math.PI / 2)
    return Array.from({ length: 7 }, (_, i): Pt => {
      const angle = base + ((i + 1) * Math.PI) / 8
      return [at.p[0] + Math.cos(angle) * w, at.p[1] + Math.sin(angle) * w]
    })
  }
  const ring = [...leftSide, ...cap(steps[steps.length - 1], true), ...rightSide.reverse(), ...cap(steps[0], false)]
  return `M${ring.map(pt).join('L')}Z`
}

const organ = (d: string, anchors: Pt[], extra: Partial<Shape> = {}): Shape => ({ d, anchors, clipped: false, ...extra })
const blob = (nodes: Node[]): Curve => spline(nodes, true)
const mirrorNodes = (nodes: readonly Node[]): Node[] =>
  nodes.map(([x, y, opt]): Node => [-x, y, opt && typeof opt.a === 'number' ? { ...opt, a: 180 - opt.a } : opt])

/** Viewer's right lung outline without the notch for the heart; mirrored it is the person's right lung. */
const LUNG: Node[] = [
  [18.5, 138.6],
  [33, 146],
  [48, 163],
  [58, 188],
  [61.5, 215],
  [60.5, 240],
  [57.5, 256.5, { k: 0.18 }],
  [44, 249.5],
  [28, 242],
  [13, 239],
  [8.6, 237, corner],
  [8.2, 218],
  [10.6, 195],
  [8.8, 172],
  [10.6, 152],
]
/** The person's left lung (viewer's right) leaves room for the heart. */
const LUNG_WITH_NOTCH: Node[] = [
  ...LUNG.slice(0, 7),
  [44, 249.5],
  [29, 242, corner],
  [30.6, 228],
  [26.6, 212],
  [18.6, 198],
  [11, 186],
  [8.9, 170],
  [10.6, 152],
]

const HEART = blob([
  [-7, 191.9],
  [-11.3, 204.6],
  [-10.4, 218.7],
  [-4.2, 230.5],
  [8, 238],
  [20.3, 239.9],
  [28.4, 236.9, { k: 0.2 }],
  [29.9, 225.8],
  [26.5, 211.7],
  [20.3, 199.9],
  [12.8, 191.8],
  [3.4, 188.6],
])
/** A tube that narrows evenly from one half width to another over its length. */
const taper = (from: number, to: number, length: number) => (s: number): number => from + (to - from) * Math.min(1, s / length)
/**
 * The great vessels, what makes the shape read as a heart: the superior vena cava entering on the person's
 * right, the aorta arching over to the left with its three branches, and the pulmonary trunk under the arch.
 * All of them start inside the heart, so only what rises above it shows.
 */
const GREAT_VESSELS =
  tube(spline([[-9, 203], [-9.2, 188], [-8.6, 171]]), taper(3.4, 2.6, 32)) +
  tube(spline([[0.6, 199], [-0.6, 185], [1.6, 174], [10, 168.2], [18.6, 172.6], [21.4, 182], [21.8, 205]]), taper(4.2, 3.4, 84), false) +
  tube(spline([[4.4, 170.6], [3, 161.8]]), 1.7) +
  tube(spline([[10, 168], [10.6, 159.4]]), 1.7) +
  tube(spline([[15.8, 170.2], [18.2, 162.6]]), 1.7) +
  tube(spline([[9.2, 199], [10, 188], [11.8, 180.6]]), 3.1)

const LIVER = blob([
  [-57, 266],
  [-50, 254.5],
  [-38, 248],
  [-22, 244.6],
  [-6, 244.6],
  [4, 247.4],
  [13, 252.4, { k: 0.2 }],
  [5, 259.6],
  [-8, 267.6],
  [-24, 278.6],
  [-40, 288],
  [-52, 293, { k: 0.22 }],
  [-56, 280],
])
const STOMACH = blob([
  [9, 256],
  [13, 251.5],
  [24, 249.5],
  [36, 252.5],
  [44, 261],
  [46.4, 274],
  [43, 288],
  [33.5, 298.5],
  [20, 304],
  [7, 304],
  [-3.6, 300.6, { k: 0.25 }],
  [-4, 294.6, { k: 0.25 }],
  [5, 293.2],
  [13.4, 288.6],
  [16.8, 278],
  [14.6, 266],
])
const SPLEEN = blob([[47, 257.5], [53.5, 259.5], [56.8, 268], [55.6, 277.5], [51, 282.5], [46.6, 278], [45.2, 267.5]])
const GALLBLADDER = blob([[-19, 276.4], [-15.6, 279.4], [-14.2, 287.6], [-17, 293.2], [-21.4, 293.6], [-23.4, 288.6], [-21.8, 280.4]])
/** Broad head under the outlet of the stomach, a body that thins out, and a tail rising behind the stomach. */
const PANCREAS = blob([
  [-20.6, 306.4],
  [-14, 302.8],
  [-5.5, 304.8],
  [8, 305.4],
  [21, 303.2],
  [31, 298.4],
  [36.6, 293.4, { k: 0.25 }],
  [38.6, 296.6, { k: 0.25 }],
  [33, 304],
  [21, 310.2],
  [8, 313.6],
  [-2.5, 315.6],
  [-9.5, 319.4],
  [-17.5, 318.8],
  [-22.4, 313],
])
/** Large intestine from the caecum up, across and down to the rectum; the pouches make it recognisable. */
const COLON_AXIS = spline([
  [-47, 376],
  [-47.8, 352],
  [-47.2, 337],
  [-43.6, 326.4],
  [-35, 322.6],
  [-20, 327],
  [0, 330.2],
  [20, 327.4],
  [35, 321],
  [43.8, 322.2],
  [47.4, 332],
  [47.8, 349],
  [45, 364],
  [34, 374],
  [20, 375],
  [8, 380],
  [1.6, 391],
])
const COLON = tube(COLON_AXIS, (s) => 5.1 + 1.25 * Math.abs(Math.sin((Math.PI * s) / 8.4)))
/**
 * Small intestine: one tube in loops inside the frame of the colon. It comes out from under the transverse colon
 * on the person's left and ends at the caecum on the right. Each entry is a loop's turning point; the tube runs
 * straight up or down between them.
 */
const LOOPS: ReadonlyArray<readonly [x: number, turnAt: number]> = [
  [33.5, 356],
  [20, 351.5],
  [6, 358],
  [-8, 350],
  [-22, 357.5],
  [-36, 357.5],
]
function smallIntestine(): string {
  const round = { k: 0.39 }
  const nodes: Node[] = [[LOOPS[0][0], 334, { a: 90 }]]
  for (let i = 0; i < LOOPS.length - 1; i += 1) {
    const [x, turnAt] = LOOPS[i]
    const next = LOOPS[i + 1][0]
    const radius = (x - next) / 2
    const down = i % 2 === 0
    // Straight to the turn, half a circle over to the next column, and on in the opposite direction.
    nodes.push([x, turnAt, { a: down ? 90 : -90, ...round }])
    nodes.push([x - radius, turnAt + (down ? radius : -radius), { a: 180, ...round }])
    nodes.push([next, turnAt, { a: down ? -90 : 90, ...round }])
  }
  // The last loop rises into the large intestine just above the caecum and ends inside it.
  nodes.push([-46.4, 348.8, { a: -160 }])
  return tube(spline(nodes), 4.3)
}
const BLADDER = blob([[0, 369.6], [8.6, 371.6], [12.6, 378.6], [9, 386], [0, 388.4], [-9, 386], [-12.6, 378.6], [-8.6, 371.6]])
/** One neutral shape for the reproductive organs: a shallow bowl under the bladder, not a second ball. */
const REPRODUCTIVE = blob([
  [-15.6, 386.4, { k: 0.2 }],
  [-11.4, 394.4],
  [0, 399.4, { a: 0 }],
  [11.4, 394.4],
  [15.6, 386.4, { k: 0.2 }],
  [9.6, 390.8],
  [0, 393.6, { a: 180 }],
  [-9.6, 390.8],
])

/** Height of the kidneys' centres: beside the last thoracic and the first lumbar vertebrae, the right one lower. */
const KIDNEY_Y = { right: 285, left: 281 }

/** Bean with the hollow side towards the spine. `side` is the viewer's side it lies on. */
function kidney(side: 1 | -1, cy: number): Curve {
  const nodes: Array<readonly [number, number]> = [
    [0, -21.5],
    [7, -18.4],
    [9.6, 0],
    [7, 18.4],
    [0, 21.5],
    [-6.6, 17.4],
    [-8, 8],
    [-5.4, 0],
    [-8, -8],
    [-6.6, -17.4],
  ]
  return blob(nodes.map(([x, y]): Node => [side * (36.5 + x), cy + y]))
}

/** One half of the brain from the front: the dome, the temporal lobe bulging low at the side, the frontal lobe. */
const BRAIN_HALF: Node[] = [
  [15, 8.2],
  [26.6, 17.6],
  [31.4, 30],
  [30.2, 41],
  [24.6, 47.6],
  [17.6, 46.4],
  [13.6, 42, { k: 0.25 }],
  [7, 44.6],
]
const BRAIN = blob([[0, 6.4, { a: 0 }], ...BRAIN_HALF, [0, 41.6, corner], ...mirrorNodes(BRAIN_HALF).reverse()])
const BRAIN_FOLD_NODES: Node[][] = [
  [[5.5, 13], [12.5, 17], [11.5, 24.5], [18.5, 28.5]],
  [[20.5, 14.5], [19, 21], [25.5, 25.5]],
  [[5, 27.5], [8.6, 33.5], [5.4, 39]],
  // The fissure above the temporal lobe
  [[14.2, 41], [20.4, 38.4], [27.8, 32.6]],
  [[19.6, 43.4], [25, 42.2]],
]
const BRAIN_FOLDS =
  line([0, 6.6], [0, 41.4]) + BRAIN_FOLD_NODES.map((fold) => line(spline(fold)) + line(spline(mirrorNodes(fold)))).join('')
const LARYNX = blob([
  [-6.4, 104.6],
  [-2.6, 103.6],
  [0, 106, corner],
  [2.6, 103.6],
  [6.4, 104.6],
  [7, 110.4],
  [4.4, 116.4],
  [0, 117.8],
  [-4.4, 116.4],
  [-7, 110.4],
])
const THYROID = blob([
  [9.4, 117.6],
  [13, 122.4],
  [12, 128.6],
  [8, 131.6],
  [4, 129.4],
  [0, 128.4],
  [-4, 129.4],
  [-8, 131.6],
  [-12, 128.6],
  [-13, 122.4],
  [-9.4, 117.6],
  [-5.4, 121.2],
  [0, 124.2],
  [5.4, 121.2],
])
const WINDPIPE =
  tube(spline([[0, 116], [0, 156]]), 4.1, false) +
  tube(spline([[-0.6, 152], [-7, 162.6], [-16, 173.6]]), 3.1) +
  tube(spline([[0.6, 152], [7, 162.6], [16, 173.6]]), 3.1)

function frontOrgans(surfaceShapes: ShapeMap): ShapeMap {
  const rightLung = spline(mirrorNodes(LUNG), true)
  const leftLung = spline(LUNG_WITH_NOTCH, true)
  return {
    // Eyes, nose and mouth are too small to draw well at this scale: the face stays one zone (no face is drawn).
    head: { ...surfaceShapes.head, anchors: [[0, 68]] },
    'ear:left': surfaceShapes['ear:left'],
    'ear:right': surfaceShapes['ear:right'],
    brain: organ(area(BRAIN), [[0, 24]], { detail: BRAIN_FOLDS, tone: 2 }),
    windpipe: organ(WINDPIPE, [], { tone: 1, inert: true }),
    larynx: organ(area(LARYNX), [[0, 111]], { tone: 3, hit: [0, 109.5, 13, 9] }),
    thyroid: organ(area(THYROID), [[0, 126.6]], { tone: 2, hit: [0, 126.5, 18, 9] }),
    'lungs:left': organ(area(rightLung), [[-36, 200]], {
      detail: line(spline([[-10, 196.4], [-34, 193.4], [-58.6, 197]])) + line(spline([[-60, 204], [-41, 226], [-21, 240.6]])),
      tone: 1,
    }),
    'lungs:right': organ(area(leftLung), [[43, 196]], { detail: line(spline([[59.4, 199], [45, 224], [33.4, 239]])), tone: 1 }),
    heart: organ(area(HEART), [[9, 216]], {
      under: GREAT_VESSELS,
      detail: line(spline([[-0.4, 194.6], [7.6, 208.4], [18.8, 232.4]])),
      tone: 3,
    }),
    spleen: organ(area(SPLEEN), [[51.6, 269.6]], { tone: 3, hit: [54, 270, 11, 16] }),
    pancreas: organ(area(PANCREAS), [[4, 310]], { tone: 3, hit: [6, 310.4, 30, 9.5] }),
    stomach: organ(area(STOMACH), [[22, 270]], { tone: 2 }),
    liver: organ(area(LIVER), [[-36, 266]], { detail: line(spline([[-3, 245.2], [-6.4, 256], [-4.6, 266.6]])), tone: 2 }),
    gallbladder: organ(area(GALLBLADDER), [[-18.6, 286]], { tone: 3, hit: [-18.6, 286.5, 10, 12.5] }),
    bowel: organ(COLON + smallIntestine(), [[6, 354.6]], { tone: 2 }),
    // The kidneys lie behind liver and stomach: dashed, and tappable where the lower pole shows below them.
    'kidney:left': organ(area(kidney(-1, KIDNEY_Y.right)), [[-36.5, 298.5]], { behind: true, tone: 3, hit: [-37, 298.5, 11, 9.5] }),
    'kidney:right': organ(area(kidney(1, KIDNEY_Y.left)), [[40, 297.4]], { behind: true, tone: 3, hit: [40, 297.4, 9.5, 8] }),
    bladder: organ(area(BLADDER), [[0, 379.4]], { tone: 3, hit: [0, 379, 16, 11] }),
    reproductive: organ(area(REPRODUCTIVE), [[0, 396.6]], { tone: 2, hit: [0, 395.4, 16, 7.5] }),
  }
}

/** Ribs as quiet hairlines behind the spine in the back view; the two lowest reach the upper poles of the kidneys. */
function ribHints(): string[] {
  const reach = [28, 40, 49, 55, 59, 61.5, 62.5, 62, 60, 56, 46, 34]
  const drop = [6, 10, 14, 17, 19, 21, 22, 22, 22, 21, 18, 13]
  return vertebrae(SPINE.thoracic).flatMap((block, i) => {
    const y = block.top + block.height / 2
    const x = block.width / 2 + 1
    const rib = (sign: number) =>
      `M${num(sign * x)} ${num(y)}Q${num(sign * reach[i] * 0.72)} ${num(y - 2)} ${num(sign * reach[i])} ${num(y + drop[i])}`
    return [rib(1), rib(-1)]
  })
}

function backOrgans(): ShapeMap {
  return {
    ...spineShapes(),
    // From behind the person's right kidney is on the viewer's right.
    'kidney:right': organ(area(kidney(1, KIDNEY_Y.right)), [[36.5, KIDNEY_Y.right]], { tone: 3 }),
    'kidney:left': organ(area(kidney(-1, KIDNEY_Y.left)), [[-36.5, KIDNEY_Y.left]], { tone: 3 }),
  }
}

const FRONT_ORGAN_HINTS: string[] = [
  line(slice(JAW_CUT, 1, 5)),
  ...both([[7.5, 140.2], [26, 143.4], [45, 142.2], [59.6, 143]]),
]
const BACK_ORGAN_HINTS: string[] = [
  ...ribHints(),
  ...both([[14.5, 343], [31, 329], [51, 322.5], [66, 330.5]]),
  ...SHOULDER_BLADES,
]

// ---------------------------------------------------------------------------------------------------------
// Head and neck in detail: the same outline, magnified, with the structures of an ear-nose-throat plate inside
// ---------------------------------------------------------------------------------------------------------

/** A closed ring through four points with exact tangents. */
const disc = (cx: number, cy: number, r: number): Curve => {
  const round = { k: 0.39 }
  return spline(
    [
      [cx, cy - r, { a: 0, ...round }],
      [cx + r, cy, { a: 90, ...round }],
      [cx, cy + r, { a: 180, ...round }],
      [cx - r, cy, { a: -90, ...round }],
    ],
    true,
  )
}
/** Mirrors the nodes of a shape to the viewer's left when `sign` is -1. */
const onSide = (sign: 1 | -1, nodes: Node[]): Node[] => (sign === 1 ? nodes : mirrorNodes(nodes))
/** A shape and its mirror image as one path. */
const twice = (nodes: Node[]): string => area(blob(nodes)) + area(blob(mirrorNodes(nodes)))

/** The brain sits above the eye sockets here: a dome with the temporal lobes low at the sides. */
const HEAD_BRAIN_HALF: Node[] = [
  [15, 8.2],
  [26.4, 17.4],
  [31, 28.4],
  [30.6, 37.4],
  [27.6, 42.6],
  [23.2, 41, { k: 0.25 }],
  [14.4, 37.4],
  [6.4, 37.6],
]
const HEAD_BRAIN = blob([[0, 6.4, { a: 0 }], ...HEAD_BRAIN_HALF, [0, 35.6, corner], ...mirrorNodes(HEAD_BRAIN_HALF).reverse()])
const HEAD_BRAIN_FOLD_NODES: Node[][] = [
  [[5.5, 13], [12.5, 17], [11.5, 24.5], [18.5, 28.5]],
  [[20.5, 14.5], [19, 21], [25.5, 25.5]],
  [[5, 25.5], [8.4, 30], [5.8, 34]],
  [[15.4, 35.8], [21, 33.8], [27.8, 28.8]],
  [[22.6, 38.6], [27.2, 37.6]],
]
const HEAD_BRAIN_FOLDS =
  line([0, 6.6], [0, 35.4]) + HEAD_BRAIN_FOLD_NODES.map((fold) => line(spline(fold)) + line(spline(mirrorNodes(fold)))).join('')

/** Eye: the rim of the bony socket, drawn open, with the globe inside it. */
function eye(sign: 1 | -1): Shape {
  const socket = blob(onSide(sign, [[16, 44.8], [22.2, 46.4], [24.6, 52.2], [22.4, 58.2], [16, 59.8], [9.8, 58], [7.6, 52.4], [9.8, 46.4]]))
  // The marker sits on the rim, not in the globe: a dot in the middle of an eye would read as a pupil.
  return organ(area(socket), [[sign * 21.6, 47.2]], { over: area(disc(sign * 16, 52.6, 5)), hollow: true, tone: 1, hit: [sign * 16.1, 52.3, 8.6, 7.6] })
}

/**
 * Ear: the auricle is the stretch of the outline itself, closed on the inside. Behind it the ear canal leads to
 * the eardrum and on to the cochlea of the inner ear.
 */
function detailedEar(sign: 1 | -1): Shape {
  const rim = slice(OUTLINE_HALF, 4, 10)
  const inside = spline([[34.8, 70.6], [35.5, 63], [36.1, 55], [37, 47.4]])
  const flipSide = (curve: Curve) => (sign === 1 ? curve : mirror(curve))
  const canal = spline(onSide(sign, [[37.6, 60.4], [33.6, 61.2], [30, 62]]))
  const hair = (nodes: Node[]) => line(spline(onSide(sign, nodes)))
  return organ(area(flipSide(rim), flipSide(inside)), [[sign * 39.4, 54.6]], {
    under: tube(canal, (s) => 1.7 - 0.05 * s) + area(disc(sign * 26.9, 62.9, 2.3)),
    detail:
      // Helix and concha of the auricle, the eardrum across the canal, and the turn of the cochlea
      hair([[38.3, 48.9], [40.5, 51.6], [40.7, 58.2], [38.9, 64.8]]) +
      hair([[37.4, 55.2], [38.7, 58.6], [37.5, 62.2]]) +
      hair([[30.5, 60.4], [30.1, 63.5]]) +
      hair([[25.5, 62.7], [26.9, 61.8], [27.9, 63.1], [26.9, 64], [26.3, 63.2]]),
    tone: 2,
    hit: [sign * 36, 59.6, 12, 14],
  })
}

/**
 * Nose and paranasal sinuses: the two nasal passages either side of the septum, the frontal sinuses above
 * them and the maxillary sinuses beside them, below the eye sockets.
 */
function noseAndSinuses(): Shape {
  const passage: Node[] = [[0.9, 50.4], [2.6, 54], [4.6, 60.4], [6.9, 66.4], [6, 70.2], [2.4, 71.2], [0.9, 69.6]]
  const maxillary: Node[] = [[10.6, 62.4], [16.6, 61.8], [21.2, 63.8], [19.8, 69.4], [14.8, 72.6], [10.4, 70.4], [9.2, 66]]
  const frontal: Node[] = [[1.3, 44.6], [1.5, 40.8], [4.8, 39.4], [7.8, 41], [7.9, 43.4], [5, 45]]
  const curl = (nodes: Node[]) => line(spline(nodes)) + line(spline(mirrorNodes(nodes)))
  return organ([passage, maxillary, frontal].map(twice).join(''), [[0, 60.4]], {
    // The turbinates: folds on the outer wall of each passage
    detail: curl([[2, 58.6], [4, 60.4], [3.2, 62.6]]) + curl([[2.2, 64], [5.4, 65.6], [4.4, 68.4]]),
    tone: 1,
    hit: [0, 60.6, 9.4, 12.4],
  })
}

/** A tooth crown seen from the front: square at the gum, rounded at the biting edge. */
function crown(cx: number, gum: number, width: number, height: number, upper: boolean): string {
  const x0 = cx - width / 2
  const x1 = cx + width / 2
  const edge = gum + (upper ? height : -height)
  const r = Math.min(width, height) * 0.42 * (upper ? 1 : -1)
  return (
    `M${num(x0)} ${num(gum)}H${num(x1)}V${num(edge - r)}Q${num(x1)} ${num(edge)} ${num(x1 - Math.abs(r))} ${num(edge)}` +
    `H${num(x0 + Math.abs(r))}Q${num(x0)} ${num(edge)} ${num(x0)} ${num(edge - r)}Z`
  )
}

/** Where upper and lower teeth meet. The mouth is closed: both rows end on this line. */
const BITE = 81.5

/**
 * One row of teeth from the central incisor outwards (incisors, canine, premolars). The gum line curves towards
 * the bite at the sides, so the crowns get shorter: an arch seen from the front, not a row of equal blocks.
 */
function teethRow(gum: number, upper: boolean, widths: readonly number[]): string {
  let out = ''
  let x = 0
  for (const width of widths) {
    const centre = x + width / 2
    const height = Math.abs(BITE - gum) - 0.2 - 0.011 * centre * centre
    const edge = BITE + (upper ? -0.2 : 0.2)
    for (const sign of [1, -1]) out += crown(sign * centre, edge + (upper ? -height : height), width - 0.3, height, upper)
    x += width
  }
  return out
}

/**
 * Mouth, teeth and jaw. The lower jaw is one bone from joint to joint, drawn open. The teeth are a closed arch
 * in hairlines, quieter than the organs around them: this is a diagram of a head, not a skull that grins.
 */
function mouthAndJaw(): Shape {
  // Outer edge from the joint in front of the ear down to the angle and round the chin; the branch tapers upwards.
  const outer: Node[] = [[30.4, 67.8, { k: 0.2 }], [30.6, 74], [29.6, 80.4], [26.6, 86], [21.4, 90.6], [12, 95.8]]
  const top: Node[] = [[14.6, 85.9, { k: 0.2 }], [20.2, 83.6], [23.6, 79], [26.2, 73], [28, 68.2, { k: 0.2 }]]
  const jaw = blob([...outer, [0, 98.6], ...mirrorNodes(outer).reverse(), ...mirrorNodes(top).reverse(), [0, 86.1], ...top])
  // The marker sits on the bite, where the person looks for "mouth and teeth".
  return organ(area(jaw), [[0, BITE]], {
    detail: teethRow(77.1, true, [3.2, 2.7, 2.7, 2.4, 2.2]) + teethRow(85.5, false, [2.3, 2.3, 2.5, 2.3, 2.2]),
    hollow: true,
    tone: 1,
    hit: [0, 85, 20, 13.5],
  })
}

/** Larynx below the chin: hyoid bone, the shield of the thyroid cartilage with its notch, and the cricoid ring. */
function larynx(): Shape {
  const shield = blob([
    [-6.2, 107.2],
    [-2.4, 106.4],
    [0, 108.8, corner],
    [2.4, 106.4],
    [6.2, 107.2],
    [7, 113],
    [5, 118.2],
    [0, 119.4],
    [-5, 118.2],
    [-7, 113],
  ])
  return organ(area(shield) + roundRect(0, 102.9, 13.6, 2.3, 1.15) + roundRect(0, 120.5, 9.4, 3, 1.4), [[0, 113.2]], {
    tone: 3,
    hit: [0, 112.4, 11, 11.5],
  })
}

const HEAD_THYROID = blob([
  [9.6, 119.6],
  [13.6, 124.8],
  [12.6, 131],
  [8.4, 134.2],
  [4.4, 131.6],
  [0, 130],
  [-4.4, 131.6],
  [-8.4, 134.2],
  [-12.6, 131],
  [-13.6, 124.8],
  [-9.6, 119.6],
  [-5.8, 123.6],
  [0, 125.8],
  [5.8, 123.6],
])
const windpipeRings = [137.6, 141, 144.4, 147.8].map((y) => line([-4.2, y], [4.2, y])).join('')

function headPlate(surfaceShapes: ShapeMap): ShapeMap {
  return {
    // The surface of head and neck: whatever no structure covers. Their markers sit on crown and side of the neck.
    head: { ...surfaceShapes.head, anchors: [[0, 3.1]], hit: undefined },
    // On this plate everything below the jaw is neck: its lower border lies outside the picture.
    // The marker of the neck lies on the line of the neck muscle, clear of larynx and thyroid in the middle.
    neck: surface(area(JAW_CUT, [80, 86], [80, 200], [-80, 200], [-80, 86]), [[-15, 113]]),
    brain: organ(area(HEAD_BRAIN), [[0, 22]], { detail: HEAD_BRAIN_FOLDS, tone: 2 }),
    'ear:left': detailedEar(-1),
    'ear:right': detailedEar(1),
    nose: noseAndSinuses(),
    'eye:left': eye(-1),
    'eye:right': eye(1),
    mouth: mouthAndJaw(),
    windpipe: organ(tube(spline([[0, 122.6], [0, 153]]), 4.2, false), [], { detail: windpipeRings, tone: 1, inert: true }),
    larynx: larynx(),
    thyroid: organ(area(HEAD_THYROID), [[0, 127.8]], { tone: 2, hit: [0, 127, 15.5, 9] }),
  }
}

const HEAD_HINTS: string[] = [
  line(slice(JAW_CUT, 1, 5)),
  // The line of the closed mouth
  line(spline([[-16.4, 81.5], [-8, 81.6], [0, 81.56], [8, 81.6], [16.4, 81.5]])),
  ...both([[19.5, 96], [14, 117], [5.5, 134.5]]),
  line(spline([[-5, 136.8], [0, 139.8], [5, 136.8]])),
  ...both([[7.5, 140.2], [26, 143.4], [45, 142.2], [59.6, 143]]),
]

// ---------------------------------------------------------------------------------------------------------
// Public data
// ---------------------------------------------------------------------------------------------------------

export interface ViewGeometry {
  /** Tappable body-surface shapes of the outer layer, keyed `name` or `name:left|right` (viewer's side). */
  surface: ShapeMap
  /** Organs of the organs layer. */
  organs: ShapeMap
  /** Hairlines of the outer layer. */
  hints: string[]
  /** Quiet hairlines behind the organs. */
  organHints: string[]
  /** Structures of the head-and-neck detail plate (front view only). */
  head: ShapeMap
  headHints: string[]
}

const FRONT_SURFACE = frontSurface()

export const FIGURE: Record<ViewId, ViewGeometry> = {
  front: {
    surface: FRONT_SURFACE,
    organs: frontOrgans(FRONT_SURFACE),
    hints: FRONT_HINTS,
    organHints: FRONT_ORGAN_HINTS,
    head: headPlate(FRONT_SURFACE),
    headHints: HEAD_HINTS,
  },
  back: { surface: backSurface(), organs: backOrgans(), hints: BACK_HINTS, organHints: BACK_ORGAN_HINTS, head: {}, headHints: [] },
}
