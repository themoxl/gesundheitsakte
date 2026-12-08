import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { BmpReviewer, PlanPhotoReviewer } from './BmpReviewer'
import { bmpCapture, bmpParse } from './fixtures'
import { BarcodeScanner } from './shared'

const T = { timeout: 10000 }

async function typeCode(value: string) {
  fireEvent.click(await screen.findByText('Code eintippen oder einfügen', {}, T))
  fireEvent.change(screen.getByLabelText('Code als Text'), { target: { value } })
  fireEvent.click(screen.getByRole('button', { name: 'Übernehmen' }))
}

describe('BMP scan', () => {
  it('combines pages, creates the capture and applies the reviewed payload', async () => {
    const api = installFakeApi({
      'POST /api/v1/medications/bmp/parse': (call) => {
        const body = call.body as { codes: Array<{ text: string }>; createCapture: boolean }
        const pages = body.codes.map((c) => Number(c.text.slice(-1)))
        return bmpParse(pages, 2, body.createCapture ? 'c1' : null)
      },
      'GET /api/v1/capture/c1': () => bmpCapture,
      'PUT /api/v1/capture/c1/payload': (call) => ({ ...bmpCapture, payload: (call.body as { payload: object }).payload }),
      'POST /api/v1/capture/c1/apply': () => ({ ...bmpCapture, status: 'applied', appliedRefs: [{ type: 'medication', id: 'm1', label: 'x' }] }),
      'GET /api/v1/medications/medications': () => ({ items: [], total: 0 }),
    })
    renderApp('/medications/scan')
    await typeCode('<MP page 1')
    expect(await screen.findByText('Seiten gescannt: 1 von 2', {}, T)).toBeInTheDocument()
    expect(screen.getByText('Es fehlen noch: Seite 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zur Prüfung' })).toBeDisabled()
    expect(screen.getByText('Testpril Beispiel')).toBeInTheDocument() // name resolved from the PZN cache

    await typeCode('<MP page 2')
    expect(await screen.findByText('Seiten gescannt: 2 von 2', {}, T)).toBeInTheDocument()
    const parseCalls = api.calls.filter((c) => c.path === '/api/v1/medications/bmp/parse')
    expect((parseCalls.at(-1)!.body as { codes: unknown[] }).codes).toHaveLength(2)

    fireEvent.click(screen.getByRole('button', { name: 'Zur Prüfung' }))
    const nameInputs = await screen.findAllByLabelText('Name', {}, T)
    expect(screen.getByText('Name fehlt – einmal eingeben')).toBeInTheDocument()
    fireEvent.change(nameInputs[1], { target: { value: 'Zweitmittel Beispiel' } })
    fireEvent.click(screen.getByRole('button', { name: 'Übernehmen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/capture/c1/apply')).toBe(true), T)
    const put = api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/capture/c1/payload')!
    const items = (put.body as { payload: { items: Array<{ name: string; name_source: string }> } }).payload.items
    expect(items[1]).toMatchObject({ name: 'Zweitmittel Beispiel', name_source: 'user' })
    const create = api.calls.find((c) => (c.body as { createCapture?: boolean } | undefined)?.createCapture)
    expect(create?.body).toMatchObject({ personId: 'p1', createCapture: true })
  })

  it('shows backend errors as info notes', async () => {
    installFakeApi({
      'POST /api/v1/medications/bmp/parse': () =>
        new Response(JSON.stringify({ detail: { code: 'bmp_wrong_root', message: 'x' } }), { status: 400 }),
    })
    renderApp('/medications/scan')
    await typeCode('not a plan')
    expect(await screen.findByText('Das ist kein Medikationsplan-Code.', {}, T)).toBeInTheDocument()
  })
})

describe('reviewers', () => {
  it('BMP reviewer: unchecking a line skips it, PZN-cache names are not AI-styled', () => {
    const onChange = vi.fn()
    const { container } = render(
      <BmpReviewer captureId="c1" kind="medications.bmp" payload={bmpCapture.payload} checks={bmpCapture.checks} onChange={onChange} />,
    )
    expect(screen.getByText('aus dem PZN-Verzeichnis')).toBeInTheDocument()
    expect(container.querySelector('.field.is-ki')).toBeNull()
    fireEvent.click(screen.getAllByLabelText('übernehmen')[0])
    const payload = onChange.mock.calls[0][0] as { items: Array<{ include: boolean; action: string }> }
    expect(payload.items[0]).toMatchObject({ include: false, action: 'skip' })
  })

  it('plan photo reviewer marks AI fields until edited', () => {
    const onChange = vi.fn()
    const payload = { items: [{ name: 'Fotomittel', name_source: 'photo', morning: '1', unit: 'Stück' }] }
    const { container, rerender } = render(
      <PlanPhotoReviewer captureId="c2" kind="medications.plan_photo" payload={payload} checks={[]} onChange={onChange} />,
    )
    expect(container.querySelectorAll('.field.is-ki').length).toBeGreaterThanOrEqual(5)
    expect(screen.getByText(/KI-Vorschläge/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Fotomittel 10 mg' } })
    const next = onChange.mock.calls[0][0] as typeof payload
    expect(next.items[0]).toMatchObject({ name: 'Fotomittel 10 mg', name_source: 'user' })
    rerender(<PlanPhotoReviewer captureId="c2" kind="medications.plan_photo" payload={next} checks={[]} onChange={onChange} />)
    expect(within(screen.getByLabelText('Name').closest('.field') as HTMLElement).queryByText('KI-Vorschlag aus Foto')).toBeNull()
  })
})

describe('BarcodeScanner', () => {
  it('detects codes in an uploaded image once and reports a missing code', async () => {
    const detect = vi
      .fn()
      .mockResolvedValueOnce([{ rawValue: '-09900015', format: 'code_39' }])
      .mockResolvedValueOnce([{ rawValue: '-09900015', format: 'code_39' }])
      .mockResolvedValueOnce([])
    const onDetect = vi.fn()
    const { container } = render(
      <BarcodeScanner formats={['code_39']} onDetect={onDetect} detectorFactory={async () => ({ detect })} />,
    )
    const input = container.querySelector('input[type="file"]') as HTMLInputElement
    const file = new File(['x'], 'code.png', { type: 'image/png' })
    fireEvent.change(input, { target: { files: [file] } })
    await waitFor(() => expect(onDetect).toHaveBeenCalledWith('-09900015', 'code_39'))
    fireEvent.change(input, { target: { files: [file] } })
    await waitFor(() => expect(detect).toHaveBeenCalledTimes(2))
    expect(onDetect).toHaveBeenCalledTimes(1) // same code only once
    fireEvent.change(input, { target: { files: [file] } })
    expect(await screen.findByText('Auf dem Foto wurde kein Code gefunden.')).toBeInTheDocument()
  })

  it('explains when the camera is unavailable', async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices')
    Object.defineProperty(navigator, 'mediaDevices', { value: undefined, configurable: true })
    render(<BarcodeScanner formats={['data_matrix']} onDetect={() => {}} detectorFactory={async () => ({ detect: vi.fn() })} />)
    fireEvent.click(screen.getByRole('button', { name: 'Kamera starten' }))
    expect(await screen.findByText(/keinen Kamerazugriff/)).toBeInTheDocument()
    if (original) Object.defineProperty(navigator, 'mediaDevices', original)
  })
})
