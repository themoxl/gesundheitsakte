import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { items, makeOverview, page, PZN, RAW_IFA } from './fixtures'
import pharmacyModule from './index'

const T = { timeout: 10000 }

function fakeBackend(extra: Parameters<typeof installFakeApi>[0] = {}) {
  return installFakeApi({
    'GET /api/v1/pharmacy/items': (call: FakeCall) =>
      call.query.get('scope') === 'household' ? page(items.filter((i) => i.personId === null)) : page(),
    'GET /api/v1/pharmacy/overview': () => makeOverview(),
    'GET /api/v1/pharmacy/locations': () => ['Bad, Spiegelschrank', 'Küche, oberes Fach'],
    'GET /api/v1/pharmacy/medications': () => makeOverview().reach,
    'GET /api/v1/notes': () => ({ items: [], total: 0 }),
    ...extra,
  })
}

async function table() {
  return (await screen.findByRole('table', { name: 'Packungen' }, T)) as HTMLTableElement
}

const rowOf = (tableEl: HTMLElement, name: string) => within(tableEl).getByText(name).closest('tr') as HTMLTableRowElement

describe('pharmacy module', () => {
  it('declares nav, routes, quick capture, reviewer, settings and widget', () => {
    expect(pharmacyModule.id).toBe('pharmacy')
    expect(pharmacyModule.nav?.[0]).toMatchObject({ to: '/pharmacy', icon: 'box', group: 'medication', order: 20, label: 'pharmacy:nav.title' })
    expect(pharmacyModule.routes?.map((r) => r.path)).toEqual(['pharmacy', 'pharmacy/scan'])
    expect(pharmacyModule.quickCapture?.[0]).toMatchObject({ id: 'pharmacy-scan', label: 'pharmacy:quick.scan', icon: 'scan', to: '/pharmacy/scan' })
    expect(pharmacyModule.captureReviewers?.[0].kind).toBe('pharmacy.package_photo')
    expect(pharmacyModule.settingsPanels?.[0].component).toBeTypeOf('function')
    expect(pharmacyModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('lists packages with state badges, owner badges and publishes the Thea context', async () => {
    const api = fakeBackend()
    renderApp('/pharmacy')
    const tableEl = await table()
    expect(await within(tableEl).findByText('Ibuprofen Beispiel')).toBeInTheDocument()

    const expired = within(rowOf(tableEl, 'Paracetamol Saft Beispiel')).getByText('abgelaufen').closest('.badge')
    expect(expired).toHaveClass('danger')
    const soon = within(rowOf(tableEl, 'Ibuprofen Beispiel')).getByText('läuft bald ab').closest('.badge')
    expect(soon).toHaveClass('warn')
    expect(within(rowOf(tableEl, 'Testomed Beispiel')).getByText('OK').closest('.badge')).toHaveClass('ok')
    expect(within(rowOf(tableEl, 'Wundsalbe Beispiel')).getByText('ohne Datum').closest('.badge')).toHaveClass('neutral')

    // household items: neutral "Haushalt" badge; person items: person chip
    expect(within(rowOf(tableEl, 'Ibuprofen Beispiel')).getByText('Haushalt')).toHaveClass('badge', 'neutral')
    expect(within(rowOf(tableEl, 'Testomed Beispiel')).getByText('Demo Kind')).toHaveClass('badge', 'person')

    // expiry with month precision, period after opening, amounts
    expect(within(rowOf(tableEl, 'Ibuprofen Beispiel')).getByText('01/2027')).toBeInTheDocument()
    expect(within(rowOf(tableEl, 'Ibuprofen Beispiel')).getByText('12 / 20 Stück')).toBeInTheDocument()
    expect(within(rowOf(tableEl, 'Nasenspray Beispiel')).getByText('nach Anbruch bis 01.02.2027')).toBeInTheDocument()
    expect(within(rowOf(tableEl, 'Paracetamol Saft Beispiel')).getByText('13.11.2026')).toBeInTheDocument()

    // the person scope asks for person + household, in stock only
    const listCall = api.calls.find((c) => c.path === '/api/v1/pharmacy/items')!
    expect(listCall.query.get('person_id')).toBe('p1')
    expect(listCall.query.get('scope')).toBe('person')
    expect(listCall.query.getAll('status')).toEqual(['in_stock'])

    await waitFor(
      () => {
        const call = api.calls.find(
          (c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'pharmacy',
        )
        expect(call).toBeTruthy()
        const body = call!.body as { personId: string; screen: string; entities: Array<{ type: string; id: string; label: string }> }
        expect(body.personId).toBe('p1')
        expect(body.screen).toBe('list')
        expect(body.entities).toContainEqual({ type: 'pharmacy_item', id: 'i3', label: 'Testomed Beispiel' })
      },
      { timeout: 10000 },
    )
  })

  it('filters by expiry state chips, search and scope', async () => {
    const api = fakeBackend()
    renderApp('/pharmacy')
    const tableEl = await table()
    await within(tableEl).findByText('Ibuprofen Beispiel')

    const chips = screen.getByRole('group', { name: 'Nach Verfall filtern' })
    const expiredChip = within(chips).getByRole('button', { name: /^Abgelaufen/ })
    expect(expiredChip).toHaveTextContent('1')
    expect(within(chips).getByRole('button', { name: /^Läuft bald ab \(≤ 3 Monate\)/ })).toHaveTextContent('2')
    expect(within(chips).getByRole('button', { name: /^Alle/ })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(expiredChip)
    expect(expiredChip).toHaveAttribute('aria-pressed', 'true')
    expect(within(tableEl).getByText('Paracetamol Saft Beispiel')).toBeInTheDocument()
    expect(within(tableEl).queryByText('Ibuprofen Beispiel')).toBeNull()

    fireEvent.click(within(chips).getByRole('button', { name: /^Alle/ }))
    fireEvent.change(screen.getByRole('searchbox', { name: 'Packungen durchsuchen' }), { target: { value: 'nasen' } })
    expect(within(tableEl).getByText('Nasenspray Beispiel')).toBeInTheDocument()
    expect(within(tableEl).queryByText('Testomed Beispiel')).toBeNull()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Packungen durchsuchen' }), { target: { value: '' } })

    // locations in the left sidebar slot
    const locations = screen.getByRole('group', { name: 'Lagerorte' })
    fireEvent.click(within(locations).getByRole('button', { name: /^Küche, oberes Fach/ }))
    expect(within(tableEl).getByText('Paracetamol Saft Beispiel')).toBeInTheDocument()
    expect(within(tableEl).queryByText('Ibuprofen Beispiel')).toBeNull()
    expect(within(chips).getByRole('button', { name: /^Alle/ })).toHaveTextContent('1')
    fireEvent.click(within(locations).getByRole('button', { name: /^Alle Orte/ }))
    expect(within(tableEl).getByText('Ibuprofen Beispiel')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Nur Haushalt' }))
    await waitFor(() =>
      expect(api.calls.some((c) => c.path === '/api/v1/pharmacy/items' && c.query.get('scope') === 'household')).toBe(true),
    )
    await waitFor(() => expect(within(tableEl).queryByText('Testomed Beispiel')).toBeNull())
    expect(within(tableEl).getByText('Ibuprofen Beispiel')).toBeInTheDocument()
  })

  it('selecting a row fills Details, Quelle and Notizen', async () => {
    const api = fakeBackend()
    renderApp('/pharmacy')
    const tableEl = await table()
    fireEvent.click(await within(tableEl).findByText('Testomed Beispiel'))
    expect(rowOf(tableEl, 'Testomed Beispiel')).toHaveAttribute('aria-selected', 'true')

    expect(await screen.findByRole('heading', { name: 'Testomed Beispiel' })).toBeInTheDocument()
    expect(screen.getByText(`PZN ${PZN}`)).toBeInTheDocument()
    expect(screen.getByText('CHB-DEMO-7')).toBeInTheDocument()
    expect(screen.getByText('Testomed Beispiel 5 mg', { selector: 'dd' })).toBeInTheDocument()
    expect(screen.getByText('42 Stück · gezählt am 01.12.2026')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Heute angebrochen' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByText('Code gescannt')).toBeInTheDocument()
    expect(screen.getByText(RAW_IFA)).toHaveClass('mono')

    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    await waitFor(() =>
      expect(
        api.calls.some(
          (c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'pharmacy_item' && c.query.get('target_id') === 'i3',
        ),
      ).toBe(true),
    )

    await waitFor(
      () => {
        const call = [...api.calls]
          .reverse()
          .find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'pharmacy')
        expect((call?.body as { selection: unknown } | undefined)?.selection).toEqual({
          type: 'pharmacy_item',
          id: 'i3',
          label: 'Testomed Beispiel',
        })
      },
      { timeout: 10000 },
    )
  })

  it('opens a package from a deep link and links the photo document', async () => {
    fakeBackend()
    renderApp('/pharmacy?item=i5')
    expect(await screen.findByRole('heading', { name: 'Wundsalbe Beispiel' }, T)).toBeInTheDocument()
    const tableEl = await table()
    expect(rowOf(tableEl, 'Wundsalbe Beispiel')).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(screen.getByRole('tab', { name: 'Quelle' }))
    expect(await screen.findByRole('link', { name: 'Foto der Packung öffnen' })).toHaveAttribute('href', '/documents/d9')
    expect(screen.getByText('Kein gescannter Code gespeichert.')).toBeInTheDocument()
  })

  it('quick actions patch the status', async () => {
    const api = fakeBackend({
      'PATCH /api/v1/pharmacy/items/i1': (call) => ({ ...items[0], ...(call.body as object) }),
    })
    renderApp('/pharmacy?item=i1')
    fireEvent.click(await screen.findByRole('button', { name: 'Aufgebraucht' }, T))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PATCH')).toBe(true))
    const patch = api.calls.find((c) => c.method === 'PATCH')!
    expect(patch.path).toBe('/api/v1/pharmacy/items/i1')
    expect(patch.body).toEqual({ status: 'used_up' })
    expect(await screen.findByText('Als aufgebraucht vermerkt')).toBeInTheDocument()
  })

  it('edits only the changed fields (an unchanged remaining amount is not sent)', async () => {
    const api = fakeBackend({
      'PATCH /api/v1/pharmacy/items/i3': (call) => ({ ...items[2], ...(call.body as object) }),
    })
    renderApp('/pharmacy?item=i3')
    fireEvent.click(await screen.findByRole('button', { name: 'Bearbeiten' }, T))
    const form = await screen.findByRole('form', { name: 'Packung bearbeiten' })
    expect(within(form).getByLabelText('Rest')).toHaveValue('42')
    expect(within(form).getByLabelText('Verfall (Monat)')).toHaveValue('2028-06')
    expect(within(form).getByText('Demo Kind', { selector: '.badge' })).toHaveClass('badge', 'person')
    await waitFor(() => expect(within(form).getByLabelText('Medikament (Plan)')).toHaveValue('m1'))

    fireEvent.change(within(form).getByLabelText('Lagerort'), { target: { value: 'Schlafzimmer' } })
    fireEvent.change(within(form).getByLabelText('Verfall (Monat)'), { target: { value: '2028-07' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(api.calls.find((c) => c.method === 'PATCH')!.body).toEqual({
      location: 'Schlafzimmer',
      expiry: '2028-07-01',
      expiryPrecision: 'month',
    })
  })

  it('creates a household package manually', async () => {
    const api = fakeBackend({
      'POST /api/v1/pharmacy/items': (call) => ({ ...items[0], ...(call.body as object), id: 'new1' }),
    })
    renderApp('/pharmacy?new=1')
    const form = await screen.findByRole('form', { name: 'Packung erfassen' }, T)
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    expect(await within(form).findByText('Bitte einen Namen angeben')).toBeInTheDocument()

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Kühlpad Beispiel' } })
    fireEvent.change(within(form).getByLabelText('Gehört zu'), { target: { value: '' } })
    fireEvent.change(within(form).getByLabelText('Packungsgröße'), { target: { value: '2,5' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')).toBe(true))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')!.body).toMatchObject({
      name: 'Kühlpad Beispiel',
      personId: null,
      quantity: 2.5,
      unit: 'Stück',
      medicationId: null,
      source: 'manual',
    })
  })

  it('shows the Reichweite of the active person', async () => {
    fakeBackend()
    renderApp('/pharmacy')
    const panel = (await screen.findByRole('heading', { name: 'Reichweite – Demo Kind' }, T)).closest('.panel') as HTMLElement
    const reachTable = await within(panel).findByRole('table', { name: 'Reichweite der Medikamente' })
    expect(within(reachTable).getByText('12.01.2027')).toBeInTheDocument()
    expect(within(reachTable).getByText('05.01.2027')).toBeInTheDocument()
    expect(within(reachTable).getByText('bei Bedarf – keine Rechnung')).toBeInTheDocument()
    expect(within(panel).getByText('Rechnung aus Bestand und Schema, keine Empfehlung.')).toBeInTheDocument()
  })

  it('offers one action when the cabinet is empty', async () => {
    fakeBackend({ 'GET /api/v1/pharmacy/items': () => page([]) })
    const { router } = renderApp('/pharmacy')
    expect(await screen.findByText('Noch keine Packungen erfasst', {}, T)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Erste Packung scannen' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/pharmacy/scan'))
  })
})
