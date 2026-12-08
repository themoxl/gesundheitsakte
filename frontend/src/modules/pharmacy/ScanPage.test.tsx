import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { items, makeScanResult, PZN, RAW_IFA } from './fixtures'

const T = { timeout: 10000 }

function fakeBackend(extra: Parameters<typeof installFakeApi>[0] = {}) {
  return installFakeApi({
    'POST /api/v1/pharmacy/scan/parse': () => makeScanResult(),
    'POST /api/v1/pharmacy/items': (call: FakeCall) => ({ ...items[2], ...(call.body as object), id: 'new1' }),
    'PUT /api/v1/medications/pzn/*': (call: FakeCall) => ({ pzn: PZN, valid: true, ...(call.body as object) }),
    'GET /api/v1/pharmacy/locations': () => ['Bad, Spiegelschrank'],
    'GET /api/v1/pharmacy/medications': () => [],
    ...extra,
  })
}

/** Use the scanner's manual entry (accessibility path, also used by keyboard-mode scanners). */
async function enterCode(raw: string) {
  fireEvent.click(await screen.findByText('Code eintippen oder einfügen', {}, T))
  fireEvent.change(screen.getByLabelText('Code als Text'), { target: { value: raw } })
  fireEvent.click(screen.getByRole('button', { name: 'Übernehmen' }))
}

describe('pharmacy scan page', () => {
  it('parses a scanned code, asks for an unknown name once and saves the package', async () => {
    const api = fakeBackend()
    renderApp('/pharmacy/scan')
    expect(await screen.findByRole('heading', { level: 1, name: 'Packung scannen' }, T)).toBeInTheDocument()
    await enterCode(RAW_IFA)

    const form = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    const parseCall = api.calls.find((c) => c.path === '/api/v1/pharmacy/scan/parse')!
    expect(parseCall.body).toEqual({ raw: RAW_IFA })

    const result = screen.getByRole('region', { name: 'Gescannte Packung' })
    expect(within(result).getByText('IFA-DataMatrix (securPharm)')).toBeInTheDocument()
    expect(within(result).getByText(`PZN ${PZN}`)).toBeInTheDocument()
    expect(within(result).getByText('PZN-Prüfziffer stimmt')).toBeInTheDocument()

    // the active person is the default owner and visible as a person badge
    expect(within(form).getByText('Demo Kind', { selector: '.badge' })).toHaveClass('badge', 'person')
    expect(within(form).getByRole('button', { name: 'Demo Kind' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(form).getByText('einmal eingeben – wird für die PZN gemerkt')).toBeInTheDocument()
    expect(within(form).getByLabelText('Verfall (Monat)')).toHaveValue('2027-03')

    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    expect(await within(form).findByText('Bitte einen Namen angeben')).toBeInTheDocument()

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Testomed Beispiel' } })
    fireEvent.change(within(form).getByLabelText('Wirkstärke'), { target: { value: '5 mg' } })
    fireEvent.change(within(form).getByLabelText('Packungsgröße'), { target: { value: '50' } })
    fireEvent.change(within(form).getByLabelText('Lagerort'), { target: { value: 'Bad, Spiegelschrank' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))

    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')!
    expect(post.body).toEqual({
      personId: 'p1',
      name: 'Testomed Beispiel',
      pzn: PZN,
      gtin: null,
      batch: 'CHB-DEMO-7',
      serial: 'DEMOSERIAL02',
      expiry: '2027-03-01',
      expiryPrecision: 'month',
      quantity: 50,
      unit: 'Stück',
      strength: '5 mg',
      form: null,
      location: 'Bad, Spiegelschrank',
      medicationId: null,
      source: 'scan',
      rawCode: RAW_IFA,
    })
    await waitFor(() => expect(api.calls.some((c) => c.method === 'PUT' && c.path === `/api/v1/medications/pzn/${PZN}`)).toBe(true))
    expect(api.calls.find((c) => c.method === 'PUT')!.body).toEqual({
      name: 'Testomed Beispiel',
      strength: '5 mg',
      form: null,
      packSize: 50,
      packUnit: 'Stück',
    })
    expect(await screen.findByText('Testomed Beispiel gespeichert – bereit für die nächste Packung')).toBeInTheDocument()
    // ready for the next package
    await waitFor(() => expect(screen.queryByRole('form', { name: 'Packung übernehmen' })).toBeNull())
  })

  it('blocks an exact duplicate and saves a separate household package from the same batch', async () => {
    const rawOther = RAW_IFA.replace('DEMOSERIAL01', 'DEMOSERIAL02')
    const api = fakeBackend({
      'POST /api/v1/pharmacy/scan/parse': (call) => {
        const duplicate = (call.body as { raw: string }).raw === RAW_IFA
        const serial = duplicate ? 'DEMOSERIAL01' : 'DEMOSERIAL02'
        return makeScanResult({
          known: { pzn: PZN, name: 'Testomed Beispiel', strength: '5 mg', form: 'Tabletten', packSize: 50, packUnit: 'Stück' },
          duplicates: duplicate ? [items[2]] : [],
          scan: { ...makeScanResult().scan, serial },
          suggestion: {
            ...makeScanResult().suggestion,
            serial,
            name: 'Testomed Beispiel',
            strength: '5 mg',
            form: 'Tabletten',
            quantity: 50,
          },
        })
      },
    })
    renderApp('/pharmacy/scan')
    await enterCode(RAW_IFA)
    const duplicateForm = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    expect(within(duplicateForm).getByRole('button', { name: 'Speichern' })).toBeDisabled()
    expect(screen.getByText('Diese Packung ist schon erfasst')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Testomed Beispiel' })).toHaveAttribute('href', '/pharmacy?item=i3')
    fireEvent.click(within(duplicateForm).getByRole('button', { name: 'Verwerfen' }))
    fireEvent.click(screen.getByRole('button', { name: 'Packung scannen' }))
    await enterCode(rawOther)

    const form = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    expect(within(form).getByLabelText('Name')).toHaveValue('Testomed Beispiel')
    expect(within(form).getByText('aus dem PZN-Speicher')).toBeInTheDocument()
    expect(screen.queryByText('Diese Packung ist schon erfasst')).toBeNull()

    fireEvent.click(within(form).getByRole('button', { name: 'Haushalt' }))
    expect(within(form).getByText('Haushalt', { selector: '.badge' })).toBeInTheDocument()
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')).toBe(true))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')!.body).toMatchObject({
      personId: null,
      name: 'Testomed Beispiel',
      quantity: 50,
      source: 'scan',
      rawCode: rawOther,
    })
    expect(api.calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('scans two packages from one batch and sends one receipt, with their individual expiry dates', async () => {
    const rawOther = RAW_IFA.replace('DEMOSERIAL01', 'DEMOSERIAL02').replace('D270300', 'D270400')
    const api = fakeBackend({
      'GET /api/v1/pharmacy/medications/m1/inventory': () => ({ medicationId: 'm1', personId: 'p1', name: 'Testomed Beispiel', pzn: PZN, items: [], receipts: [] }),
      'POST /api/v1/pharmacy/scan/parse': (call) => {
        const first = (call.body as { raw: string }).raw === RAW_IFA
        const serial = first ? 'DEMOSERIAL01' : 'DEMOSERIAL02'
        const expiry = first ? '2027-03-31' : '2027-04-30'
        return makeScanResult({
          scan: { ...makeScanResult().scan, serial, expiry },
          suggestion: { ...makeScanResult().suggestion, serial, expiry },
        })
      },
      'POST /api/v1/pharmacy/medications/m1/receipts': () => ({ packageCount: 2 }),
    })
    renderApp('/pharmacy/scan?medication=m1')
    fireEvent.click(await screen.findByRole('button', { name: 'Packung scannen' }, T))
    await enterCode(RAW_IFA)
    const first = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    fireEvent.change(within(first).getByLabelText('Name'), { target: { value: 'Testomed Beispiel' } })
    fireEvent.change(within(first).getByLabelText('Packungsgröße'), { target: { value: '50' } })
    expect(within(first).queryByLabelText('Anzahl identischer Packungen')).toBeNull()
    fireEvent.click(within(first).getByRole('button', { name: 'Zur Abholung hinzufügen' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Nächste Packung scannen' }, T))
    await enterCode(RAW_IFA)
    expect(await screen.findByText('Diese Seriennummer ist schon in dieser Abholung erfasst.', {}, T)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zur Abholung hinzufügen' })).toBeDisabled()
    fireEvent.click(within(screen.getByRole('form', { name: 'Packung übernehmen' })).getByRole('button', { name: 'Verwerfen' }))

    fireEvent.click(screen.getByRole('button', { name: 'Nächste Packung scannen' }))
    await enterCode(rawOther)
    const second = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    expect(within(second).getByLabelText('Name')).toHaveValue('Testomed Beispiel')
    expect(within(second).getByLabelText('Packungsgröße')).toHaveValue('50')
    expect(within(second).getByLabelText('Verfall (Monat)')).toHaveValue('2027-04')
    fireEvent.click(within(second).getByRole('button', { name: 'Zur Abholung hinzufügen' }))
    expect(screen.getByRole('heading', { name: '2 Packungen zur Übernahme' })).toBeInTheDocument()
    expect(api.calls.some((call) => call.path.endsWith('/receipts'))).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Abholung speichern' }))
    expect(await screen.findByText('2 Packungen erhalten', {}, T)).toBeInTheDocument()
    const receipts = api.calls.filter((call) => call.path.endsWith('/receipts'))
    expect(receipts).toHaveLength(1)
    expect(receipts[0].body).toMatchObject({
      id: expect.stringMatching(/^[a-f0-9]{32}$/),
      packages: [
        { serial: 'DEMOSERIAL01', batch: 'CHB-DEMO-7', expiry: '2027-03-01', quantity: 50, count: 1 },
        { serial: 'DEMOSERIAL02', batch: 'CHB-DEMO-7', expiry: '2027-04-01', quantity: 50, count: 1 },
      ],
    })
    expect(api.calls.some((call) => call.method === 'POST' && call.path === '/api/v1/pharmacy/items')).toBe(false)
  })

  it('adds two identical packs manually and uses the photo only for the expiry', async () => {
    const capture = {
      id: 'c1', status: 'review', payload: { expiry: '2027-09-30', expiry_precision: 'month', expiry_text: '09/2027' },
      checks: [],
    }
    const api = fakeBackend({
      'GET /api/v1/pharmacy/medications/m1/inventory': () => ({ medicationId: 'm1', personId: 'p1', name: 'Testomed Beispiel', items: [], receipts: [] }),
      'POST /api/v1/pharmacy/medications/m1/receipts': () => ({ packageCount: 2 }),
      'POST /api/v1/documents': () => ({ document: { id: 'd1' }, duplicate: false }),
      'POST /api/v1/capture/extract': () => capture,
      'GET /api/v1/capture/c1': () => capture,
      'POST /api/v1/capture/c1/discard': () => ({ ...capture, status: 'discarded' }),
    })
    renderApp('/pharmacy/scan?medication=m1')
    fireEvent.click(await screen.findByRole('button', { name: 'Packung manuell eingeben' }, T))
    const form = await screen.findByRole('form', { name: 'Packung manuell eingeben' }, T)
    expect(within(form).getByLabelText('Name')).toHaveValue('Testomed Beispiel')
    fireEvent.change(within(form).getByLabelText('Charge'), { target: { value: 'DEMO-L1' } })
    fireEvent.change(within(form).getByLabelText('Packungsgröße'), { target: { value: '100' } })
    fireEvent.change(within(form).getByLabelText('Anzahl identischer Packungen'), { target: { value: '2' } })
    fireEvent.change(within(form).getByLabelText('Verfallsdatum fotografieren'), {
      target: { files: [new File(['synthetic'], 'verfall.jpg', { type: 'image/jpeg' })] },
    })
    const apply = await within(form).findByRole('button', { name: 'Datum übernehmen' }, T)
    expect(within(form).getByRole('button', { name: 'Zur Abholung hinzufügen' })).toBeDisabled()
    fireEvent.click(apply)
    await waitFor(() => expect(within(form).getByRole('button', { name: 'Zur Abholung hinzufügen' })).toBeEnabled())
    expect(within(form).getByLabelText('Verfall (Monat)')).toHaveValue('2027-09')
    fireEvent.click(within(form).getByRole('button', { name: 'Zur Abholung hinzufügen' }))
    expect(screen.getByText('je 100 Stück')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Abholung speichern' }))
    expect(await screen.findByText('2 Packungen erhalten', {}, T)).toBeInTheDocument()
    expect(api.calls.find((call) => call.path.endsWith('/receipts'))?.body).toMatchObject({
      packages: [{ count: 2, quantity: 100, expiry: '2027-09-01', batch: 'DEMO-L1', source: 'manual' }],
    })
    expect(api.calls.some((call) => call.path === '/api/v1/capture/c1/discard')).toBe(true)
    expect(api.calls.some((call) => call.path === '/api/v1/capture/c1/apply')).toBe(false)
  })

  it('asks for the expiry of OTC codes and shows failed checks in the info tone', async () => {
    const api = fakeBackend({
      'POST /api/v1/pharmacy/scan/parse': () =>
        makeScanResult({
          scan: {
            ...makeScanResult().scan,
            format: 'code39',
            pzn: '01234567',
            ppn: null,
            batch: null,
            serial: null,
            expiry: null,
            expiryPrecision: null,
            checks: [{ rule: 'pzn_check_digit', status: 'fail', message: 'PZN-Prüfziffer stimmt nicht' }],
          },
          suggestion: {
            ...makeScanResult().suggestion,
            pzn: '01234567',
            batch: null,
            serial: null,
            expiry: null,
            expiryPrecision: null,
          },
        }),
    })
    renderApp('/pharmacy/scan')
    await enterCode('-01234567')
    const form = await screen.findByRole('form', { name: 'Packung übernehmen' }, T)
    expect(screen.getByText('PZN-Strichcode (Code 39)')).toBeInTheDocument()
    const failed = screen.getByText('PZN-Prüfziffer stimmt nicht').closest('.note-strip')
    expect(failed).toHaveClass('note-strip', 'info')
    expect(failed).not.toHaveClass('warning')
    expect(within(form).getByText('Der Code liefert kein Verfallsdatum. Du kannst es eingeben oder den Aufdruck fotografieren.')).toBeInTheDocument()

    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Halsbonbon Beispiel' } })
    fireEvent.change(within(form).getByLabelText('Verfall (Monat)'), { target: { value: '2027-09' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')).toBe(true))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/pharmacy/items')!.body).toMatchObject({
      pzn: null,
      expiry: '2027-09-01',
      expiryPrecision: 'month',
      rawCode: '-01234567',
    })
    // a PZN with a wrong check digit is never taught to the cache
    expect(api.calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('uploads a package photo and explains that reading photos is not available yet', async () => {
    const api = fakeBackend({
      'POST /api/v1/documents': () => ({ document: { id: 'd1' }, duplicate: false }),
      'POST /api/v1/capture/extract': () =>
        new Response(JSON.stringify({ detail: { code: 'not_implemented', message: 'AI extraction is not available yet' } }), {
          status: 501,
          headers: { 'Content-Type': 'application/json' },
        }),
    })
    renderApp('/pharmacy/scan')
    const input = await screen.findByLabelText('Foto aufnehmen oder wählen', {}, T)
    fireEvent.change(input, { target: { files: [new File(['synthetic'], 'packung.jpg', { type: 'image/jpeg' })] } })
    expect(await screen.findByText(/Auslesen von Fotos ist noch nicht verfügbar/, {}, T)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Foto öffnen' })).toHaveAttribute('href', '/documents/d1')
    const extract = api.calls.find((c) => c.path === '/api/v1/capture/extract')!
    expect(extract.body).toEqual({ documentId: 'd1', kind: 'pharmacy.package_photo' })
  })

  it('reviews an extracted photo inline and applies it', async () => {
    const capture = {
      id: 'c1',
      personId: 'p1',
      documentId: 'd1',
      kind: 'pharmacy.package_photo',
      module: 'pharmacy',
      method: 'ai',
      model: 'synthetic',
      schemaVersion: 1,
      status: 'review',
      payload: { name: 'Fotomed Beispiel', pzn: PZN, expiry_text: 'Verw. bis 03/2027', expiry: '2027-03-31', expiry_precision: 'month', household: false },
      checks: [{ item: '/name', rule: 'verbatim', status: 'warn', message: 'Nicht wörtlich im erkannten Text gefunden', bbox: null, pageNo: null }],
      error: null,
      appliedAt: null,
      appliedRefs: null,
      createdAt: '2026-12-03T10:00:00Z',
      updatedAt: '2026-12-03T10:00:00Z',
    }
    const api = fakeBackend({
      'POST /api/v1/documents': () => ({ document: { id: 'd1' }, duplicate: false }),
      'POST /api/v1/capture/extract': () => capture,
      'GET /api/v1/capture/c1': () => capture,
      'PUT /api/v1/capture/c1/payload': (call) => ({ ...capture, payload: (call.body as { payload: object }).payload }),
      'POST /api/v1/capture/c1/apply': () => ({ ...capture, status: 'applied' }),
    })
    renderApp('/pharmacy/scan')
    const input = await screen.findByLabelText('Foto aufnehmen oder wählen', {}, T)
    fireEvent.change(input, { target: { files: [new File(['synthetic'], 'packung.jpg', { type: 'image/jpeg' })] } })
    const name = await screen.findByDisplayValue('Fotomed Beispiel', {}, T)
    expect(name.closest('.field')).toHaveClass('is-ki')
    expect(screen.getByText('Nicht wörtlich im erkannten Text gefunden')).toHaveClass('badge', 'warn')

    const photoPanel = name.closest('.pha-photo') as HTMLElement
    fireEvent.change(within(photoPanel).getByLabelText('Lagerort'), { target: { value: 'Flur' } })
    fireEvent.click(within(photoPanel).getByRole('button', { name: 'Übernehmen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/capture/c1/apply')).toBe(true))
    const put = api.calls.find((c) => c.path === '/api/v1/capture/c1/payload')!
    expect(put.body).toMatchObject({ payload: { name: 'Fotomed Beispiel', location: 'Flur' } })
    expect(await screen.findByText('Packung aus dem Foto übernommen')).toBeInTheDocument()
  })
})
