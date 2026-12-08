import { describe, expect, it } from 'vitest'
import { placePointer, type Box } from './pointerPlace'

const view = { width: 1200, height: 900 }
const bubble = { width: 280, height: 52 }
const label = { width: 400, height: 22 }
const mark = { width: 20, height: 20 }

function overlaps(a: Box, b: Box): boolean {
  return a.left < b.left + b.width && b.left < a.left + a.width && a.top < b.top + b.height && b.top < a.top + a.height
}

/** Eine Tabelle wie die Prüfmatrix: Zeilen zu 52 px, je Zelle eine Textzeile in der Mitte. */
function table(rows: number, columns: number[], firstTop = 100, rowHeight = 52): Box[] {
  const boxes: Box[] = []
  for (let row = 0; row < rows; row += 1) {
    for (const left of columns) boxes.push({ left, top: firstTop + row * rowHeight + 18, width: 70, height: 16 })
  }
  return boxes
}

describe('pointer bubble placement', () => {
  it('frei: die Blase steht wie bisher bündig unter dem Ring', () => {
    const ring = { left: 300, top: 200, width: 90, height: 60 }
    const place = placePointer({ ring, bubble, label, mark, view, obstacles: [] })
    expect(place.shape).toBe('bubble')
    expect(place.left).toBe(300)
    expect(place.top).toBeGreaterThan(ring.top + ring.height)
  })

  it('in der Tabelle verdeckt es keine Nachbarzeile: das Schild sitzt auf der Kante des Rings', () => {
    // Zeile 5 ist gezeigt (Ring um ihre zweite Zelle); rechts reicht die Tabelle fast an Theas Spalte.
    const cells = table(12, [40, 140, 240, 340, 440, 540, 640])
    const iframe = { left: 800, top: 0, width: 400, height: 900 }
    const ring = { left: 136, top: 100 + 5 * 52 - 4, width: 98, height: 60 }
    const slim = { width: 400, height: 18 }
    // Der Text der gezeigten Zelle zählt mit – auch das Schild auf der Kante darf ihn nicht verdecken.
    const obstacles = [...cells, iframe]
    const place = placePointer({ ring, bubble, label: slim, mark, view, obstacles })
    expect(place.shape).toBe('edge')
    const shown = { left: place.left, top: place.top, width: place.width ?? slim.width, height: slim.height }
    expect(obstacles.some((obstacle) => overlaps(shown, obstacle))).toBe(false)
    // Es hängt sichtbar am Ring: auf seiner Unterkante.
    expect(place.top).toBeLessThan(ring.top + ring.height)
    expect(place.top + slim.height).toBeGreaterThan(ring.top + ring.height)
  })

  it('ist neben der Zeile Platz, steht dort die ganze Blase – nicht über der Nachbarzeile', () => {
    // Nur zwei Spalten: rechts davon ist frei.
    const cells = table(12, [40, 140])
    const ring = { left: 136, top: 100 + 5 * 52 - 4, width: 98, height: 60 }
    const place = placePointer({ ring, bubble, label, mark, view, obstacles: cells })
    expect(place.shape).toBe('bubble')
    const shown = { left: place.left, top: place.top, width: bubble.width, height: bubble.height }
    expect(cells.some((cell) => overlaps(shown, cell))).toBe(false)
    expect(overlaps(shown, ring)).toBe(false)
    // Nah am Ring geblieben.
    expect(place.left).toBeLessThan(ring.left + ring.width + 40)
    expect(Math.abs(place.top - ring.top)).toBeLessThan(ring.height + 20)
  })

  it('kein freier Platz: nur das × an der Ecke des Rings', () => {
    const ring = { left: 300, top: 300, width: 90, height: 40 }
    // Text überall ringsum, dicht an dicht.
    const obstacles: Box[] = []
    for (let top = 0; top < view.height; top += 14) {
      for (let left = 0; left < view.width; left += 50) {
        const cell = { left, top, width: 48, height: 12 }
        if (!overlaps(cell, { left: ring.left - 12, top: ring.top - 12, width: ring.width + 24, height: ring.height + 24 })) obstacles.push(cell)
      }
    }
    const place = placePointer({ ring, bubble, label, mark, view, obstacles })
    expect(place.shape).toBe('mark')
    expect(Math.abs(place.left + mark.width / 2 - (ring.left + ring.width))).toBeLessThanOrEqual(1)
  })

  it('bleibt im Fenster, auch wenn der Ring am Rand steht', () => {
    const ring = { left: 1100, top: 840, width: 90, height: 50 }
    const place = placePointer({ ring, bubble, label, mark, view, obstacles: [] })
    expect(place.left).toBeGreaterThanOrEqual(8)
    expect(place.left + (place.width ?? bubble.width)).toBeLessThanOrEqual(view.width - 8)
    expect(place.top + bubble.height).toBeLessThanOrEqual(view.height - 8)
  })
})
