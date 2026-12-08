/** Reviewer for `immunizations.impfbuch_page`: edits the payload only, shows server checks per field. Synthetic data. */
import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '@/core/api'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { installFakeApi } from '@/test/fakeApi'
import { ImpfbuchReviewer } from './ImpfbuchReviewer'

const initial = {
  entries: [
    {
      administered_on: '2099-01-01',
      vaccine_name: 'Boostrix',
      batch: 'SYN123',
      provider_text: 'Synthetische Praxis',
      provider_id: null,
      dose_number: null,
      targets_text: 'Tetanus, Diphtherie, Keuchhusten',
      product_id: 'tdap',
      targets: ['tetanus', 'diphtheria', 'pertussis'],
      include: true,
    },
    {
      administered_on: null,
      vaccine_name: 'Unleserlich',
      batch: null,
      provider_text: null,
      provider_id: null,
      dose_number: null,
      targets_text: null,
      product_id: null,
      targets: [],
      include: true,
    },
  ],
}

const checks: CaptureReviewerProps['checks'] = [
  { item: '/entries/0/administered_on', rule: 'date_not_future', status: 'fail', message: 'Datum liegt in der Zukunft' },
  { item: '/entries/0/vaccine_name', rule: 'mapped', status: 'ok', message: 'Impfstoff im Katalog erkannt' },
  { item: '/entries/1/vaccine_name', rule: 'mapped', status: 'warn', message: 'Impfstoff nicht im Katalog – Zielkrankheiten bitte wählen' },
  { item: '/entries/1/targets', rule: 'targets_present', status: 'warn', message: 'keine Zielkrankheit zugeordnet' },
]

const catalog = {
  loaded: true,
  sources: ['synthetisch'],
  dueSoonDays: 60,
  targets: [
    { id: 'tetanus', names: { de: 'Tetanus', en: 'Tetanus' }, aliases: [] },
    { id: 'diphtheria', names: { de: 'Diphtherie', en: 'Diphtheria' }, aliases: [] },
    { id: 'pertussis', names: { de: 'Pertussis (Keuchhusten)', en: 'Pertussis' }, aliases: [] },
    { id: 'tbe', names: { de: 'FSME', en: 'TBE' }, aliases: [] },
  ],
  products: [],
  rules: [],
}

function Harness({ spy }: { spy: (payload: Record<string, unknown>) => void }) {
  const [payload, setPayload] = useState<Record<string, unknown>>(initial)
  return (
    <ImpfbuchReviewer
      captureId="cap1"
      kind="immunizations.impfbuch_page"
      payload={payload}
      checks={checks}
      onChange={(next) => {
        spy(next)
        setPayload(next)
      }}
    />
  )
}

function renderReviewer() {
  installFakeApi({ 'GET /api/v1/immunizations/catalog': () => catalog })
  const spy = vi.fn()
  render(
    <QueryClientProvider client={createQueryClient()}>
      <Harness spy={spy} />
    </QueryClientProvider>,
  )
  return spy
}

type Payload = { entries: Array<Record<string, unknown>> }

describe('ImpfbuchReviewer', () => {
  it('shows check badges per field and the printed diseases', async () => {
    renderReviewer()
    expect(screen.getByText('Datum liegt in der Zukunft')).toHaveClass('badge', 'warn')
    expect(screen.getByText('Impfstoff im Katalog erkannt')).toHaveClass('badge', 'ok')
    expect(screen.getByText('keine Zielkrankheit zugeordnet')).toHaveClass('badge', 'warn')
    expect(screen.getByText('Gedruckt: „Tetanus, Diphtherie, Keuchhusten“')).toBeInTheDocument()
    expect((await screen.findAllByRole('checkbox', { name: 'Tetanus' }))[0]).toBeChecked()
    // unconfirmed AI fields are dashed violet
    expect(screen.getAllByLabelText('Impfstoff')[0].closest('.field')).toHaveClass('is-ki')
  })

  it('edits the payload and never confirms anything itself', async () => {
    const spy = renderReviewer()
    const user = userEvent.setup()
    const name = screen.getAllByLabelText('Impfstoff')[1]
    await user.clear(name)
    await user.type(name, 'Encepur')
    const renamed = spy.mock.calls.at(-1)![0] as Payload
    expect(renamed.entries[1]).toMatchObject({ vaccine_name: 'Encepur', product_id: null, targets: [] })
    expect(name.closest('.field')).not.toHaveClass('is-ki')

    const fsme = (await screen.findAllByRole('checkbox', { name: 'FSME' }))[1]
    await user.click(fsme)
    expect((spy.mock.calls.at(-1)![0] as Payload).entries[1].targets).toEqual(['tbe'])

    await user.click(screen.getAllByRole('checkbox', { name: 'übernehmen' })[1])
    expect((spy.mock.calls.at(-1)![0] as Payload).entries[1].include).toBe(false)
    expect(screen.getByRole('region', { name: 'Impfung 2' })).toHaveAttribute('data-excluded', 'true')
    // the first entry is untouched
    expect((spy.mock.calls.at(-1)![0] as Payload).entries[0]).toEqual(initial.entries[0])
  })
})
