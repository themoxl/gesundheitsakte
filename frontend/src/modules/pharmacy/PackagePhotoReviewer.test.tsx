import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { PZN } from './fixtures'
import { PackagePhotoReviewer } from './PackagePhotoReviewer'

const basePayload = {
  name: 'Fotomed Beispiel',
  pzn: PZN,
  batch: 'CHB-FOTO-1',
  expiry_text: 'Verw. bis 03/2027',
  expiry: '2027-03-31',
  expiry_precision: 'month',
  quantity: 20,
  unit: 'Stück',
  strength: null,
  form: null,
  location: null,
  household: false,
  name_from_cache: false,
}

const checks: CaptureReviewerProps['checks'] = [
  { item: '/pzn', rule: 'pzn_check_digit', status: 'ok', message: 'PZN-Prüfziffer stimmt' },
  { item: '/batch', rule: 'verbatim', status: 'warn', message: 'Nicht wörtlich im erkannten Text gefunden' },
  { item: '/expiry', rule: 'plausible', status: 'fail', message: 'Verfallsdatum liegt unplausibel weit in der Zukunft' },
]

function Harness({ onChange, payload = basePayload }: { onChange: (p: Record<string, unknown>) => void; payload?: Record<string, unknown> }) {
  const [value, setValue] = useState<Record<string, unknown>>(payload)
  return (
    <PackagePhotoReviewer
      captureId="c1"
      kind="pharmacy.package_photo"
      payload={value}
      checks={checks}
      onChange={(next) => {
        setValue(next)
        onChange(next)
      }}
    />
  )
}

const fieldOf = (label: string) => screen.getByLabelText(label).closest('.field') as HTMLElement

describe('PackagePhotoReviewer', () => {
  it('marks AI-read fields as KI until edited and shows checks per field', () => {
    const onChange = vi.fn()
    render(<Harness onChange={onChange} />)
    expect(fieldOf('Name')).toHaveClass('is-ki')
    expect(fieldOf('PZN')).toHaveClass('is-ki')
    expect(fieldOf('Verfall wie gedruckt')).toHaveClass('is-ki')
    expect(fieldOf('Verfall (Monat)')).toHaveClass('is-ki')
    expect(screen.getByLabelText('Verfall (Monat)')).toHaveValue('2027-03')
    expect(fieldOf('Packungsgröße')).toHaveClass('is-ki')
    // empty or user-chosen fields are not AI suggestions
    expect(fieldOf('Wirkstärke')).not.toHaveClass('is-ki')
    expect(fieldOf('Lagerort')).not.toHaveClass('is-ki')

    expect(screen.getByText('Nicht wörtlich im erkannten Text gefunden').closest('.badge')).toHaveClass('warn')
    expect(screen.getByText('Verfallsdatum liegt unplausibel weit in der Zukunft').closest('.badge')).toHaveClass('warn')
    expect(screen.queryByText('PZN-Prüfziffer stimmt')).toBeNull()

    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Fotomed Beispiel forte' } })
    expect(fieldOf('Name')).not.toHaveClass('is-ki')
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ name: 'Fotomed Beispiel forte', pzn: PZN }))

    fireEvent.change(screen.getByLabelText('Verfall (Monat)'), { target: { value: '2027-04' } })
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ expiry: '2027-04-01', expiry_precision: 'month' }))
    expect(fieldOf('Verfall (Monat)')).not.toHaveClass('is-ki')

    fireEvent.change(screen.getByLabelText('Packungsgröße'), { target: { value: '2,5' } })
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ quantity: 2.5 }))

    fireEvent.click(screen.getByLabelText('Haushaltsartikel (für alle)'))
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ household: true }))
  })

  it('does not mark a name from the PZN cache as AI value', () => {
    render(<Harness onChange={vi.fn()} payload={{ ...basePayload, name_from_cache: true }} />)
    expect(fieldOf('Name')).not.toHaveClass('is-ki')
    expect(screen.getByText('Name aus dem PZN-Speicher')).toBeInTheDocument()
  })

  it('never confirms with Enter alone', () => {
    render(<Harness onChange={vi.fn()} />)
    const notPrevented = fireEvent.keyDown(screen.getByLabelText('Name'), { key: 'Enter' })
    expect(notPrevented).toBe(false)
  })
})
