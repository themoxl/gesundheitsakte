import { describe, expect, it } from 'vitest'
import { defaultPrefs, DOCK_DEFAULT, loadPrefs, PREFS_KEY, savePrefs, type TheaPrefs } from './prefs'

describe('Thea preferences', () => {
  it('falls back to defaults for unknown or broken values', () => {
    localStorage.setItem(
      PREFS_KEY,
      JSON.stringify({
        concept: 'kristall',
        palette: 'neon',
        motion: 'yes',
        layout: 'side',
        open: 1,
        hidden: 'yes',
        dockWidth: 100,
        position: { x: 'a', y: 2 },
        pillPosition: [1, 2],
      }),
    )
    const prefs = loadPrefs()
    expect(prefs.concept).toBe('prisma')
    expect(prefs.palette).toBe('daemmerung')
    expect(typeof prefs.motion).toBe('boolean')
    expect(prefs.layout).toBe('dock')
    expect(typeof prefs.open).toBe('boolean')
    expect(prefs.hidden).toBe(false)
    expect(prefs.dockWidth).toBe(DOCK_DEFAULT)
    expect(prefs.position).toBeNull()
    expect(prefs.pillPosition).toBeNull()
  })

  it('survives non-JSON storage content', () => {
    localStorage.setItem(PREFS_KEY, '{nope')
    expect(loadPrefs().concept).toBe('prisma')
    localStorage.setItem(PREFS_KEY, 'null')
    expect(loadPrefs().layout).toBe('dock')
  })

  it('Thea is shown unless hidden via the top bar', () => {
    expect(defaultPrefs().hidden).toBe(false)
    expect(loadPrefs().hidden).toBe(false)
    localStorage.setItem(PREFS_KEY, JSON.stringify({ open: true }))
    expect(loadPrefs().hidden).toBe(false)
  })

  it('round-trips valid values including window and pill positions', () => {
    const prefs: TheaPrefs = {
      ...loadPrefs(),
      concept: 'pulsar',
      palette: 'polarlicht',
      layout: 'float',
      hidden: true,
      dockWidth: 500,
      position: { x: 40, y: 60 },
      pillPosition: { x: 900, y: 700 },
    }
    savePrefs(prefs)
    expect(loadPrefs()).toEqual(prefs)
  })

  it('rejects non-finite positions', () => {
    localStorage.setItem(PREFS_KEY, JSON.stringify({ position: { x: 1, y: null }, pillPosition: { x: 'Infinity', y: 3 } }))
    expect(loadPrefs().position).toBeNull()
    expect(loadPrefs().pillPosition).toBeNull()
  })
})
