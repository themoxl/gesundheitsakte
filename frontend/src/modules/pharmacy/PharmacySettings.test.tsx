import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { demoAdmin, installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { items, makeOverview, page } from './fixtures'

const T = { timeout: 10000 }

describe('pharmacy settings panel and widget', () => {
  it('saves the household reminder person and the lead days (admin)', async () => {
    const api = installFakeApi({
      'GET /api/v1/pharmacy/settings': () => ({ householdPersonId: null, reorderLeadDays: 7 }),
      'PUT /api/v1/pharmacy/settings': (call) => ({ householdPersonId: null, reorderLeadDays: 7, ...(call.body as object) }),
    })
    renderApp('/settings?tab=module-pharmacy')
    const form = await screen.findByRole('form', { name: 'Hausapotheke' }, T)
    const person = within(form).getByLabelText('Ablauf-Erinnerungen für Haushaltsartikel an')
    expect(person).toHaveValue('')
    expect(within(form).getByLabelText('Vorlauf für „Rezept holen bis“ (Tage)')).toHaveValue(7)

    fireEvent.change(within(form).getByLabelText('Vorlauf für „Rezept holen bis“ (Tage)'), { target: { value: '61' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    expect(await within(form).findByText('Bitte eine ganze Zahl von 0 bis 60 angeben')).toBeInTheDocument()

    fireEvent.change(person, { target: { value: 'p1' } })
    fireEvent.change(within(form).getByLabelText('Vorlauf für „Rezept holen bis“ (Tage)'), { target: { value: '10' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PUT' && c.path === '/api/v1/pharmacy/settings')).toBe(true))
    expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/pharmacy/settings')!.body).toEqual({
      householdPersonId: 'p1',
      reorderLeadDays: 10,
    })
    expect(await screen.findByText('Einstellungen gespeichert')).toBeInTheDocument()
  })

  it('is read-only for members', async () => {
    installFakeApi({
      'GET /api/v1/auth/me': () => ({ ...demoAdmin, role: 'member' }),
      'GET /api/v1/pharmacy/settings': () => ({ householdPersonId: 'p1', reorderLeadDays: 14 }),
    })
    renderApp('/settings?tab=module-pharmacy')
    const form = await screen.findByRole('form', { name: 'Hausapotheke' }, T)
    expect(within(form).getByText('Nur Verwalter können diese Einstellungen ändern.')).toBeInTheDocument()
    expect(within(form).getByLabelText('Ablauf-Erinnerungen für Haushaltsartikel an')).toBeDisabled()
    expect(within(form).getByLabelText('Ablauf-Erinnerungen für Haushaltsartikel an')).toHaveValue('p1')
    expect(within(form).getByRole('button', { name: 'Speichern' })).toBeDisabled()
  })

  it('shows expiry counts and soon expiring packages on the start page', async () => {
    installFakeApi({
      'GET /api/v1/pharmacy/overview': () => makeOverview(),
      'GET /api/v1/pharmacy/items': (call) => {
        const states = call.query.getAll('state')
        return page(items.filter((i) => states.includes(i.expiryState)))
      },
    })
    renderApp('/')
    expect(await screen.findByText('1 abgelaufen', {}, T)).toHaveClass('badge', 'danger')
    expect(screen.getByText('2 laufen bald ab')).toHaveClass('badge', 'warn')
    expect(screen.getByText('1 ohne Datum')).toBeInTheDocument()
    const link = await screen.findByRole('link', { name: 'Paracetamol Saft Beispiel' })
    expect(link).toHaveAttribute('href', '/pharmacy?item=i2')
    expect(screen.getByRole('link', { name: 'Zur Hausapotheke' })).toHaveAttribute('href', '/pharmacy')
  })
})
