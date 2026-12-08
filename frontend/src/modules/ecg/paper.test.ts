import { describe, expect, it } from 'vitest'
import { bands, clampWindow, formatSeconds, msToMm, tracePath } from './paper'

describe('ECG paper geometry', () => {
  it('maps 25 mm/s and 10 mm/mV', () => {
    expect(msToMm(1000)).toBe(25)
    expect(tracePath([0, 40], [0, 1], 20, 1)).toBe('M0.000 20.000L1.000 10.000')
  })

  it('keeps gaps as separate subpaths and peaks when decimating', () => {
    expect(tracePath([0, 2, 4, 6], [0, null, 0.5, 0.5], 10, 1)).toBe('M0.000 10.000M0.100 5.000L0.150 5.000')
    const time = Array.from({ length: 100 }, (_, i) => i * 2)
    const values = time.map((t) => (t === 100 ? 1.2 : 0))
    const path = tracePath(time, values, 20, 50)
    expect(path).toContain(' 8.000') // 20 - 1.2 * 10: the R peak survives the min/max decimation
    expect(path.split(/[ML]/).length - 1).toBeLessThan(20)
  })

  it('sizes lead bands by amplitude in 5 mm steps', () => {
    const [first, second] = bands({ I: [0, 1.6, -0.2], II: [0, 0.3, null] })
    expect(first).toEqual({ lead: 'I', top: 0, height: 35, zero: 25 })
    expect(second).toEqual({ lead: 'II', top: 35, height: 25, zero: 50 })
  })

  it('formats seconds and clamps windows', () => {
    expect(formatSeconds(2500, 'de-DE')).toBe('2,5 s')
    expect(formatSeconds(3000, 'en')).toBe('3 s')
    expect(clampWindow(9000, 2000, 30000, 12000)).toEqual({ fromMs: 2000, toMs: 9000 })
    expect(clampWindow(0, 30000, 30000, 12000)).toEqual({ fromMs: 0, toMs: 12000 })
    expect(clampWindow(5000, 5000, 30000, 12000)).toEqual({ fromMs: 5000, toMs: 9000 })
  })
})
