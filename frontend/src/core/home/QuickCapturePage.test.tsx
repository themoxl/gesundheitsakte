import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { fakeOverview } from '@/modules/vitals/testFixtures'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'

describe('quick capture page', () => {
  it('shows a module subtitle hook (last value) under the tile label', async () => {
    installFakeApi({ 'GET /api/v1/vitals/overview': () => fakeOverview() })
    renderApp('/capture/quick')
    const tile = await screen.findByRole('button', { name: /Blutdruck/ }, { timeout: 10000 })
    await screen.findByText(/128\/82/, {}, { timeout: 10000 })
    expect(tile).toHaveTextContent('128/82')
    expect(tile).toHaveTextContent('30.11.2026')
  })
})
