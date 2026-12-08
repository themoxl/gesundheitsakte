import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { clearPointer, pointAtRef, pointedElement, resetPointerForTest, THEA_POINTER_ID } from './TheaPointer'

afterEach(() => {
  act(() => resetPointerForTest())
})

describe('TheaPointer', () => {
  it('points at [data-thea-ref] elements and announces the hint', async () => {
    render(
      <div>
        <input data-thea-ref="capture_field:/items/0/value" aria-label="Wert" />
      </div>,
    )
    let found = false
    await act(async () => {
      found = pointAtRef('capture_field:/items/0/value', 'Hier den Wert prüfen')
    })
    expect(found).toBe(true)
    expect(pointedElement()).toBe(screen.getByLabelText('Wert'))
    expect(document.getElementById(THEA_POINTER_ID)).not.toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent('Thea zeigt: Hier den Wert prüfen')
    await act(async () => clearPointer())
    expect(pointedElement()).toBeNull()
  })

  it('returns false for unknown or hidden targets', () => {
    render(
      <div hidden>
        <button type="button" data-thea-ref="observation:o1">
          x
        </button>
      </div>,
    )
    expect(pointAtRef('observation:missing')).toBe(false)
    expect(pointAtRef('observation:o1')).toBe(false)
  })

  it('Escape ends the pointing', async () => {
    render(
      <button type="button" data-thea-ref="note:n1">
        Notiz
      </button>,
    )
    await act(async () => {
      pointAtRef('note:n1')
    })
    expect(pointedElement()).not.toBeNull()
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(pointedElement()).toBeNull()
  })
})
