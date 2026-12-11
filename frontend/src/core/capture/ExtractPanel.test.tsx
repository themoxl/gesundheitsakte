import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { fakeDocument } from '@/core/documents/testData'
import { TheaKarte } from '@/core/thea/TheaKarte'
import type { TheaCard } from '@/core/thea/types'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { DocumentExtract } from './ExtractPanel'

/** Invented capture kinds: one meant for photos at the ear, two for other documents. */
const schema = (kind: string, de: string, documentKinds: string[], bodyAreas: string[] = []) => ({
  kind, module: kind.split('.')[0], documentKinds, bodyAreas, schemaVersion: 1, label: { de, en: de }, jsonSchema: {},
})
const SCHEMAS = [
  schema('procedures.befund', 'Befund', ['examination_report', 'letter', 'other']),
  schema('procedures.hearing', 'Hörtest', ['examination_report', 'photo', 'other'], ['ear']),
  schema('allergies.pass', 'Allergiepass', ['allergy_pass', 'photo', 'other']),
]
const photo = fakeDocument({ id: 'photo', kind: 'other', title: 'Synthetisches Foto', mime: 'image/jpeg', pageCount: 1 })

function install(areas: string[]) {
  return installFakeApi({
    'GET /api/v1/capture/schemas': () => SCHEMAS,
    'GET /api/v1/documents': () => ({ items: [photo], total: 1 }),
    'GET /api/v1/body/assignments': () => ({ assignments: areas.map((area) => ({ area, side: null, system: 'sensory' })), origin: 'derived', canWrite: true }),
    'POST /api/v1/capture/extract': () => ({ id: 'cap1', status: 'pending' }),
  })
}

describe('reading the values of one document', () => {
  it('offers the kind meant for where the document is placed first and starts it for this document', async () => {
    const api = install(['ear'])
    const { router } = renderApp('/doc', [{ path: 'doc', element: <DocumentExtract personId="p1" documentId="photo" /> }])
    const kind = await screen.findByRole('combobox', { name: 'Was erfassen?' }, { timeout: 10000 })
    await waitFor(() => expect(kind).toHaveValue('procedures.hearing'))
    expect(screen.queryByRole('combobox', { name: 'Dokument' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Erfassung starten' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/capture/cap1'))
    expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/capture/extract')?.body).toEqual({ documentId: 'photo', kind: 'procedures.hearing' })
  })

  it('without a body part, kinds for the document kind come first in alphabetical order', async () => {
    install([])
    renderApp('/doc', [{ path: 'doc', element: <DocumentExtract personId="p1" documentId="photo" /> }])
    const kind = await screen.findByRole('combobox', { name: 'Was erfassen?' }, { timeout: 10000 })
    await waitFor(() => expect(within(kind).getAllByRole('option').map((option) => option.textContent)).toEqual(['Allergiepass', 'Befund', 'Hörtest']))
  })
})

describe('Thea cards that lead somewhere', () => {
  const base: TheaCard = {
    id: 'c1', personId: 'p1', threadId: 't1', kind: 'erfassen', title: 'Synthetisches Foto', details: null, dueAt: null,
    status: 'offen', statementId: null, resultType: null, resultId: null, targetType: 'document', targetId: 'photo',
    targetLabel: 'Synthetisches Foto', targetUrl: '/documents/photo', createdAt: '2026-12-09T10:00:00Z', updatedAt: '2026-12-09T10:00:00Z',
  }

  it('"Auslesen": the card holds the reading of the open document and is done once it starts', async () => {
    install(['ear'])
    const onDecide = vi.fn(async () => {})
    const { router } = renderApp('/card', [{ path: 'card', element: <TheaKarte card={base} status="offen" onDecide={onDecide} /> }])
    const card = await screen.findByRole('group', { name: 'Auslesen' }, { timeout: 10000 })
    await waitFor(() => expect(within(card).getByRole('combobox', { name: 'Was erfassen?' })).toHaveValue('procedures.hearing'))
    expect(within(card).queryByRole('button', { name: 'Übernehmen' })).not.toBeInTheDocument()
    fireEvent.click(within(card).getByRole('button', { name: 'Erfassung starten' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/capture/cap1'))
    expect(onDecide).toHaveBeenCalledWith('apply')
  })

  it('"Frage für den Arzt": names the record the note will be attached to', async () => {
    install([])
    const questions = { ...base, kind: 'arztfrage', title: 'Fragen für den Arzt – Synthetisches Foto', details: '- Erste Frage?\n- Zweite Frage?' }
    renderApp('/card', [{ path: 'card', element: <TheaKarte card={questions} status="offen" onDecide={async () => {}} /> }])
    const card = await screen.findByRole('group', { name: 'Frage für den Arzt' }, { timeout: 10000 })
    expect(within(card).getByText('Wird angefügt an: Synthetisches Foto')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Übernehmen' })).toBeInTheDocument()
  })
})
