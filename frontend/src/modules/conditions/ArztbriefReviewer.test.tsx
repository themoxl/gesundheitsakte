/** Reviewer for `conditions.arztbrief`: edits the payload only, shows server checks per field. Synthetic data. */
import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '@/core/api'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { installFakeApi } from '@/test/fakeApi'
import { ArztbriefReviewer } from './ArztbriefReviewer'

const initial = {
  document_date: '2026-03-12',
  provider_name: 'Synthetische Klinik',
  provider_id: null,
  diagnoses: [
    { text: 'Synthese-Syndrom', icd10_code: 'X00.0 V', status: 'suspected', status_text: 'V.a.', onset: '2099', resolved: null, include: true },
    { text: 'Zweite Diagnose', icd10_code: null, status: null, status_text: null, onset: null, resolved: null, include: true },
  ],
}

const checks: CaptureReviewerProps['checks'] = [
  { item: '/diagnoses/0/text', rule: 'verbatim', status: 'warn', message: 'nicht wörtlich im Text' },
  { item: '/diagnoses/0/onset', rule: 'date_not_future', status: 'fail', message: 'Datum liegt in der Zukunft' },
  { item: '/diagnoses/1/status', rule: 'status_present', status: 'warn', message: 'Status nicht angegeben – bitte wählen' },
  { item: '/document_date', rule: 'date_not_future', status: 'ok', message: 'Datum plausibel' },
]

function Harness({ spy }: { spy: (payload: Record<string, unknown>) => void }) {
  const [payload, setPayload] = useState<Record<string, unknown>>(initial)
  return (
    <ArztbriefReviewer
      captureId="cap1"
      kind="conditions.arztbrief"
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
  installFakeApi({ 'GET /api/v1/conditions/icd10gm': () => [] })
  const spy = vi.fn()
  render(
    <QueryClientProvider client={createQueryClient()}>
      <Harness spy={spy} />
    </QueryClientProvider>,
  )
  return spy
}

describe('ArztbriefReviewer', () => {
  it('shows check badges per field with their tone', () => {
    renderReviewer()
    expect(screen.getByText('nicht wörtlich im Text')).toHaveClass('badge', 'warn')
    expect(screen.getByText('Datum liegt in der Zukunft')).toHaveClass('badge', 'warn')
    expect(screen.getByText('Status nicht angegeben – bitte wählen')).toHaveClass('badge', 'warn')
    expect(screen.getByText('Datum plausibel')).toHaveClass('badge', 'ok')
    expect(screen.getByText('Gedruckt: „V.a.“')).toBeInTheDocument()
  })

  it('edits the payload via onChange and marks edited fields as no longer AI', async () => {
    const spy = renderReviewer()
    const user = userEvent.setup()
    const text = screen.getAllByLabelText('Diagnose')[0]
    expect(text.closest('.field')).toHaveClass('is-ki')
    await user.clear(text)
    await user.type(text, 'Korrigiert')
    const last = spy.mock.calls.at(-1)![0] as typeof initial
    expect(last.diagnoses[0].text).toBe('Korrigiert')
    expect(last.diagnoses[1]).toEqual(initial.diagnoses[1])
    expect(text.closest('.field')).not.toHaveClass('is-ki')

    const status = screen.getAllByLabelText('Status')[1] as HTMLSelectElement
    expect(status.value).toBe('')
    await user.selectOptions(status, 'resolved')
    expect((spy.mock.calls.at(-1)![0] as typeof initial).diagnoses[1].status).toBe('resolved')

    await user.click(screen.getAllByRole('checkbox', { name: 'übernehmen' })[1])
    expect((spy.mock.calls.at(-1)![0] as typeof initial).diagnoses[1].include).toBe(false)
    expect(screen.getByRole('region', { name: 'Diagnose 2' })).toHaveAttribute('data-excluded', 'true')
  })
})
