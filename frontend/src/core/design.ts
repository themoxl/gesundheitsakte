/**
 * Design (colour world) switch - docs/design.md §5.
 * `<html data-design="daemmerung|sternenlicht|polarlicht">`, persisted in localStorage (and as server setting
 * `theme` by the settings UI), fires `window` event `design-gewechselt` with `{ id }`.
 * public/design-init.js applies the stored value before the first paint.
 */
export const DESIGNS = [
  { id: 'daemmerung', name: 'Dämmerung', tones: 'Violett · Abendrot', themeColor: '#322b44' },
  { id: 'sternenlicht', name: 'Sternenlicht', tones: 'Nachtblau · Eisblau', themeColor: '#0e1824' },
  { id: 'polarlicht', name: 'Polarlicht', tones: 'Petrol · Türkis', themeColor: '#13252a' },
] as const

export type DesignId = (typeof DESIGNS)[number]['id']
export const DESIGN_STORAGE_KEY = 'gesundheitsakte.design'
export const DESIGN_EVENT = 'design-gewechselt'

export function isDesignId(value: unknown): value is DesignId {
  return DESIGNS.some((d) => d.id === value)
}

export function getDesign(): DesignId {
  const current = document.documentElement.getAttribute('data-design')
  return isDesignId(current) ? current : 'daemmerung'
}

export function storedDesign(): DesignId {
  try {
    const value = localStorage.getItem(DESIGN_STORAGE_KEY)
    return isDesignId(value) ? value : 'daemmerung'
  } catch {
    return 'daemmerung'
  }
}

export function setDesign(id: DesignId | string): DesignId {
  const design = isDesignId(id) ? id : 'daemmerung'
  const root = document.documentElement
  root.setAttribute('data-design', design)
  root.style.colorScheme = 'dark'
  try {
    localStorage.setItem(DESIGN_STORAGE_KEY, design)
  } catch {
    /* storage blocked: valid until reload */
  }
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (meta) meta.content = DESIGNS.find((d) => d.id === design)!.themeColor
  window.dispatchEvent(new CustomEvent(DESIGN_EVENT, { detail: { id: design } }))
  return design
}
