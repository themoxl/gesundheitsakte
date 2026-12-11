import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { fakeImportRecord, fakePreview } from './testFixtures'

function chooseFile(name: string) {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement
  const file = new File(['synthetic'], name, { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
  fireEvent.change(input, { target: { files: [file] } })
}

describe('vitals import wizard', { timeout: 30000 }, () => {
  it('detects the diary layout, lets the user remap and imports only new rows', async () => {
    const previews: unknown[] = []
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => [],
      'GET /api/v1/vitals/imports': () => ({ items: [fakeImportRecord({ id: 'old', filename: 'alt.csv', kind: 'table', layout: 'generic' })], total: 1 }),
      'POST /api/v1/vitals/import/preview': (call) => {
        previews.push(call.body)
        return fakePreview()
      },
      'POST /api/v1/vitals/import/commit': () => fakeImportRecord(),
    })
    renderApp('/vitals/import')
    expect(await screen.findByRole('heading', { name: 'Vitalwerte importieren' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText(/Morgens Sys \| Morgens Dia/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Importverlauf anzeigen' }))
    expect(await screen.findByText('alt.csv')).toBeInTheDocument() // history in the right sidebar
    await userEvent.click(screen.getByRole('button', { name: 'Notizen zu alt.csv' }))
    expect(await screen.findByRole('heading', { name: 'alt.csv' })).toBeInTheDocument()
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'vitals_import' && c.query.get('target_id') === 'old')).toBe(true))
    await userEvent.click(screen.getByRole('tab', { name: 'Importe' }))

    chooseFile('tagebuch.xlsx')
    expect(await screen.findByText('Tagebuch (morgens/abends)')).toBeInTheDocument()
    expect(screen.getByText('1 neu · 1 schon vorhanden · 1 mit Fehlern')).toBeInTheDocument()
    const preview = screen.getByRole('table', { name: 'Vorschau' })
    expect(within(preview).getByText('Wert unplausibel (Tippfehler?) (Systolisch)')).toBeInTheDocument()
    expect(within(preview).getByText('vorhanden')).toBeInTheDocument()

    // mapping table shows the detected fields and slots
    const mapping = screen.getByRole('table', { name: 'Spaltenzuordnung' })
    expect((within(mapping).getByLabelText('Bedeutung von Morgens Sys') as HTMLSelectElement).value).toBe('systolic')
    expect((within(mapping).getByLabelText('Tageszeit von Abends Sys') as HTMLSelectElement).value).toBe('evening')

    // change the evening time -> preview must be refreshed before importing
    const evening = screen.getByLabelText('Uhrzeit abends') as HTMLInputElement
    fireEvent.change(evening, { target: { value: '21:30' } })
    const importButton = screen.getByRole('button', { name: '1 Messung importieren' })
    expect(importButton).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Vorschau aktualisieren' }))
    await waitFor(() => expect(previews).toHaveLength(2))
    await waitFor(() => expect(screen.getByRole('button', { name: '1 Messung importieren' })).toBeEnabled())

    await userEvent.click(screen.getByRole('button', { name: '1 Messung importieren' }))
    expect(await screen.findByText('1 Messung importiert')).toBeInTheDocument()
    const commit = api.calls.find((c) => c.path === '/api/v1/vitals/import/commit')
    expect(commit).toBeTruthy()
    expect(commit?.method).toBe('POST')
  })

  it('shows a readable error for files that are not tables', async () => {
    installFakeApi({
      'GET /api/v1/vitals/overview': () => [],
      'POST /api/v1/vitals/import/preview': () => new Response(JSON.stringify({ detail: { code: 'unreadable_file', message: 'x' } }), { status: 400 }),
    })
    renderApp('/vitals/import')
    await screen.findByRole('heading', { name: 'Vitalwerte importieren' }, { timeout: 10000 })
    chooseFile('kaputt.xlsx')
    expect(await screen.findByRole('alert')).toHaveTextContent('nicht als Tabelle lesen')
  })

  it('uploads an Apple Health export and polls the job progress', async () => {
    let polls = 0
    const api = installFakeApi({
      'GET /api/v1/vitals/overview': () => [],
      'POST /api/v1/vitals/import/apple-health': () =>
        fakeImportRecord({ id: 'ah1', kind: 'apple_health', filename: 'export.zip', status: 'queued', progress: { bytes: 0, totalBytes: 1000 } }),
      'GET /api/v1/vitals/imports/ah1': () => {
        polls += 1
        return polls === 1
          ? fakeImportRecord({ id: 'ah1', kind: 'apple_health', filename: 'export.zip', status: 'running', progress: { bytes: 400, totalBytes: 1000 }, createdCount: 10 })
          : fakeImportRecord({ id: 'ah1', kind: 'apple_health', filename: 'export.zip', status: 'done', createdCount: 25, duplicateCount: 0, rejectedCount: 0 })
      },
    })
    renderApp('/vitals/import')
    await screen.findByRole('heading', { name: 'Vitalwerte importieren' }, { timeout: 10000 })
    await userEvent.click(screen.getByRole('tab', { name: 'Apple Health' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Puls' }))
    chooseFile('export.zip')
    expect(await screen.findByText(/40 % gelesen/)).toBeInTheDocument()
    expect(await screen.findByText('25 neu · 0 schon vorhanden · 0 übersprungen', {}, { timeout: 10000 })).toBeInTheDocument()
    const upload = api.calls.find((c) => c.path === '/api/v1/vitals/import/apple-health')
    expect(upload).toBeTruthy()
  })
})
