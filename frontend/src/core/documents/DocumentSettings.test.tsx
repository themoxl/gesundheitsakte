/** Settings panels of the documents core: OCR + watch folder, export + backups (synthetic data only). */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { exportUrl } from './ExportBackupPanel'

const T = { timeout: 10000 }

const inbox = {
  enabled: true,
  interval: 60,
  kind: 'other',
  path: 'C:/synthetic/data/inbox',
  folders: [{ personId: 'p1', slug: 'demo-kind', name: 'Demo Kind', files: 2 }],
  unknownFiles: 1,
  unassignedFiles: 0,
  failedFiles: 0,
  lastRun: { at: '2026-03-12T10:00:00Z', imported: 3, duplicates: 1, unassigned: 0, failed: 0, waiting: 0 },
  nextRun: '2026-03-12T10:01:00Z',
}

describe('documents settings panels', { timeout: 30000 }, () => {
  it('shows OCR state and the watch folder, saves settings and scans now', async () => {
    let saved: unknown = null
    const api = installFakeApi({
      'GET /api/v1/documents/settings': () => ({ ocrEnabled: true, ocrLanguages: 'deu+eng', ocrAvailable: false, textSources: ['text_layer', 'ocr'] }),
      'PUT /api/v1/documents/settings': (call: FakeCall) => ({ ocrEnabled: false, ocrLanguages: 'deu', ocrAvailable: false, textSources: ['text_layer', 'ocr'], ...(call.body as object) }),
      'GET /api/v1/documents/inbox': () => inbox,
      'PUT /api/v1/documents/inbox': (call: FakeCall) => {
        saved = call.body
        return { ...inbox, ...(call.body as object) }
      },
      'POST /api/v1/documents/inbox/scan': () => ({ imported: 2, duplicates: 0, unassigned: 1, failed: 0, waiting: 0, busy: false, documentIds: ['d1', 'd2'] }),
    })
    renderApp('/settings?tab=module-documents-ocr')
    expect(await screen.findByText('OCRmyPDF nicht installiert', {}, T)).toBeInTheDocument()
    expect(screen.getByText(/uv sync --extra ocr/)).toBeInTheDocument()
    expect(await screen.findByText('C:/synthetic/data/inbox', {}, T)).toBeInTheDocument()
    expect(screen.getByText('inbox/demo-kind/')).toBeInTheDocument()
    expect(screen.getByText(/3 übernommen, 1 doppelt/)).toBeInTheDocument()

    const ocr = screen.getByRole('region', { name: 'Texterkennung (OCR)' })
    await userEvent.click(within(ocr).getByRole('checkbox', { name: 'Texterkennung verwenden' }))
    await userEvent.click(within(ocr).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/documents/settings')?.body).toEqual({ ocrEnabled: false, ocrLanguages: 'deu+eng' }), T)

    const folder = screen.getByRole('region', { name: 'Eingangsordner' })
    const interval = within(folder).getByLabelText('Prüfabstand (Sekunden)')
    await userEvent.clear(interval)
    await userEvent.type(interval, '120')
    await userEvent.click(within(folder).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(saved).toEqual({ enabled: true, interval: 120, kind: 'other' }), T)

    await userEvent.click(within(folder).getByRole('button', { name: 'Jetzt einlesen' }))
    expect(await screen.findByText(/2 übernommen, 0 doppelt, 1 ohne Zuordnung/, {}, T)).toBeInTheDocument()
  })

  it('builds export links and creates a backup while polling the job', async () => {
    let state: 'idle' | 'running' | 'done' = 'idle'
    let polls = 0
    const backup = { name: 'gesundheitsakte-backup-20260312-100000.zip', size: 4096, modifiedAt: '2026-03-12T10:00:00Z' }
    const overview = () => ({
      backups: state === 'done' ? [backup] : [],
      folder: 'C:/synthetic/data/backups',
      auto: { enabled: false, hour: 2, keep: 7 },
      nextAuto: null,
      lastJob: state === 'idle' ? null : { id: 'j1', status: state, error: null, result: null, createdAt: '2026-03-12T10:00:00Z' },
    })
    const api = installFakeApi({
      'GET /api/v1/backup': () => {
        if (state === 'running' && ++polls >= 2) state = 'done'
        return overview()
      },
      'POST /api/v1/backup': () => {
        state = 'running'
        return { jobId: 'j1' }
      },
      'POST /api/v1/backup/gesundheitsakte-backup-20260312-100000.zip/verify': () => ({ ok: true, files: 5, createdAt: null, appVersion: '0.1.0' }),
    })
    renderApp('/settings?tab=module-documents-backup')
    const link = await screen.findByRole('link', { name: 'Export herunterladen' }, T)
    expect(link).toHaveAttribute('href', '/api/v1/export/download?format=zip&person_id=p1')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Originaldateien beilegen' }))
    expect(link).toHaveAttribute('href', '/api/v1/export/download?format=zip&person_id=p1&include_documents=true')

    expect(await screen.findByText('Noch keine Sicherung', {}, T)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sicherung jetzt erstellen' }))
    expect((await screen.findAllByText('Sicherung läuft …', {}, T)).length).toBeGreaterThan(0)
    expect(await screen.findByText(backup.name, {}, { timeout: 15000 })).toBeInTheDocument()
    expect(await screen.findByText('Sicherung erstellt.', {}, T)).toBeInTheDocument()
    expect(api.calls.filter((c) => c.method === 'GET' && c.path === '/api/v1/backup').length).toBeGreaterThanOrEqual(3)

    await userEvent.click(screen.getByRole('button', { name: 'Prüfen' }))
    expect(await screen.findByText('Sicherung in Ordnung: 5 Dateien geprüft.', {}, T)).toBeInTheDocument()
    expect(screen.getByText(/app restore/)).toBeInTheDocument()
  })

  it('export URL helper omits the person for "all persons" and documents for non-zip formats', () => {
    expect(exportUrl('', 'json', true)).toBe('/api/v1/export/download?format=json')
    expect(exportUrl('p1', 'csv', true)).toBe('/api/v1/export/download?format=csv&person_id=p1')
  })
})
