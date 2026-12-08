import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '@/core/api'
import { installFakeApi } from '@/test/fakeApi'
import type { LabItem } from './api'
import { confirmableIndexes, LabReportReviewer } from './LabReportReviewer'
import { catalog } from './testData'

const items: LabItem[] = [
  {
    raw_name: 'Hämoglobin (Hb)', raw_value: '13,1', raw_unit: 'g/dl', raw_reference: '12 - 16', raw_date: '12.03.26', code: 'hb',
    code_source: 'catalog', collected_on: '2026-03-12', include: true, confirmed: false, value_num: 13.1, unit: 'g/dL', value_ok: true,
  },
  {
    raw_name: 'Synthetikwert', raw_value: '4,2', raw_unit: 'U/l', code: null, collected_on: '2026-03-12', include: true, confirmed: false,
    value_num: 4.2, unit: 'U/L', value_ok: true,
  },
  { raw_name: 'TSH', raw_value: 'folgt', code: null, collected_on: '2026-03-12', include: true, confirmed: false, value_ok: false, no_result: true },
]
const checks = [
  { item: '/items/0/code', rule: 'mapped', status: 'ok' as const, message: 'Code zugeordnet' },
  { item: '/items/1/code', rule: 'mapped', status: 'warn' as const, message: 'Kein Code zugeordnet' },
  { item: '/items/2/value', rule: 'value_parsed', status: 'fail' as const, message: 'Kein Messwert' },
]

function setup(onChange = vi.fn()) {
  installFakeApi({ 'GET /api/v1/labs/catalog': () => catalog })
  render(
    <QueryClientProvider client={createQueryClient()}>
      <LabReportReviewer captureId="c1" kind="labs.lab_report" payload={{ lab_name: 'Synthetisches Labor', items }} checks={checks} onChange={onChange} />
    </QueryClientProvider>,
  )
  return onChange
}

describe('LabReportReviewer', () => {
  it('maps a code by hand (code_source user) and keeps the raw value', async () => {
    const onChange = setup()
    const select = screen.getByRole('combobox', { name: 'Zuordnung für Synthetikwert' })
    await screen.findAllByRole('option', { name: 'Leukozyten' })
    fireEvent.change(select, { target: { value: 'wbc' } })
    const payload = onChange.mock.calls.at(-1)![0] as { items: LabItem[] }
    expect(payload.items[1]).toMatchObject({ code: 'wbc', code_source: 'user', raw_value: '4,2' })
    expect(payload.items[0]).toEqual(items[0])
  })

  it('stores corrections separately from the printed value', () => {
    const onChange = setup()
    fireEvent.change(screen.getByRole('textbox', { name: 'Wert für Hämoglobin (Hb)' }), { target: { value: '13,7' } })
    const payload = onChange.mock.calls.at(-1)![0] as { items: LabItem[] }
    expect(payload.items[0]).toMatchObject({ raw_value: '13,1', corrected_value: '13,7' })
  })

  it('confirms all rows without failing checks', () => {
    const onChange = setup()
    expect(screen.getByText('Kein Messwert')).toBeInTheDocument()
    expect(screen.getByText('Kein Code zugeordnet')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Alle bestätigen' }))
    const payload = onChange.mock.calls.at(-1)![0] as { items: LabItem[] }
    expect(payload.items.map((i) => i.confirmed)).toEqual([true, true, false])
  })

  it('confirmableIndexes skips excluded and failing items', () => {
    expect(confirmableIndexes(items, checks)).toEqual([0, 1])
    expect(confirmableIndexes([{ ...items[0], include: false }], [])).toEqual([])
  })

  it('unconfirmed rows look like AI suggestions until confirmed', () => {
    setup()
    const row = screen.getByText('Hämoglobin (Hb)').closest('tr')!
    expect(row).toHaveClass('lab-ki')
  })
})
