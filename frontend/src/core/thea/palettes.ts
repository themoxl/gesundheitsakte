/**
 * Thea's figures ("Gestalten") and colour worlds ("Farbwelten") - port of Thea `theaPrefs.ts`
 * (see HERKUNFT.md). The app only offers the three app designs as colour worlds. Hex values are allowed
 * here: the Thea palette is an explicit exception in docs/design.md §1.
 */
import type { CSSProperties } from 'react'

export type TheaConcept = 'prisma' | 'orbit' | 'vektor' | 'pulsar'
export type TheaPalette = 'daemmerung' | 'sternenlicht' | 'polarlicht'
/** Ghost states (`data-state` on the SVG); "thinking" also covers working with tools. */
export type TheaMood = 'ready' | 'listening' | 'thinking' | 'speaking' | 'waiting'

export const CONCEPT_IDS: readonly TheaConcept[] = ['prisma', 'orbit', 'vektor', 'pulsar']
export const PALETTE_IDS: readonly TheaPalette[] = ['daemmerung', 'sternenlicht', 'polarlicht']
export const MOODS: readonly TheaMood[] = ['ready', 'listening', 'thinking', 'speaking', 'waiting']

export const CONCEPTS: Record<TheaConcept, { name: string; description: string }> = {
  prisma: { name: 'Prisma', description: 'Drei schwebende Platten, ein offener Glaswürfel.' },
  orbit: { name: 'Orbit', description: 'Offene Bögen halten einen Lichtkern in Balance.' },
  vektor: { name: 'Vektor', description: 'Schlanke Flügel geben dem Licht eine Richtung.' },
  pulsar: { name: 'Pulsar', description: 'Zwei Keramikarme halten eine dunkle Linse in einem Messingring.' },
}

export interface PaletteDef {
  name: string
  tones: string
  swatch: [string, string]
  colors: Record<string, string>
}

/** Colour values per colour world - set as `--ghost-*` on pill and panel. */
export const PALETTES: Record<TheaPalette, PaletteDef> = {
  daemmerung: {
    name: 'Dämmerung',
    tones: 'Violett · Abendrot',
    swatch: ['#625082', '#ff9565'],
    colors: {
      'shell-light': '#625082',
      'shell-mid': '#34263f',
      'shell-dark': '#17121e',
      edge: '#ff9565',
      core: '#ff9565',
      'core-light': '#fff1dc',
      trace: '#ff9565',
      shadow: '#17121e',
    },
  },
  sternenlicht: {
    name: 'Sternenlicht',
    tones: 'Nachtblau · Eisblau',
    swatch: ['#4f80c8', '#baf7ff'],
    colors: {
      'shell-light': '#a5c8e3',
      'shell-mid': '#4e637e',
      'shell-dark': '#151e32',
      edge: '#ffe3b9',
      core: '#91edff',
      'core-light': '#f6ffff',
      trace: '#a5dafa',
      shadow: '#080d16',
    },
  },
  polarlicht: {
    name: 'Polarlicht',
    tones: 'Petrol · Türkis',
    swatch: ['#316871', '#94f6ed'],
    colors: {
      'shell-light': '#4b8995',
      'shell-mid': '#244a58',
      'shell-dark': '#10232d',
      edge: '#93e5e2',
      core: '#81eee4',
      'core-light': '#eafff8',
      trace: '#71cdf7',
      shadow: '#041219',
    },
  },
}

/** The colour world as CSS variables for the figures. */
export function paletteStyle(palette: TheaPalette): CSSProperties {
  const style: Record<string, string> = {}
  const def = PALETTES[palette] ?? PALETTES.daemmerung
  for (const [name, value] of Object.entries(def.colors)) style[`--ghost-${name}`] = value
  return style as CSSProperties
}

/** State words (German, thea.md §8). The UI uses i18n keys `thea:states.*`; this is the reference data. */
export const STATE_WORDS: Record<TheaMood, string> = {
  ready: 'Bereit',
  thinking: 'Arbeitet',
  speaking: 'Schreibt',
  waiting: 'Wartet',
  listening: 'Hört zu',
}

/** Status dot colour per state (thea.md §8); `listening` has none until speech exists. */
export const STATE_DOT: Record<TheaMood, string | null> = {
  ready: '#a3d4b2',
  thinking: '#b89cff',
  speaking: '#ff9565',
  waiting: '#ff9565',
  listening: null,
}

export function isConcept(value: unknown): value is TheaConcept {
  return typeof value === 'string' && (CONCEPT_IDS as readonly string[]).includes(value)
}

export function isPalette(value: unknown): value is TheaPalette {
  return typeof value === 'string' && (PALETTE_IDS as readonly string[]).includes(value)
}
