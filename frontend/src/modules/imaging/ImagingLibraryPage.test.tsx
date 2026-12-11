import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { makeOverview } from '@/core/body/figure/overview.fixture'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import imagingModule from './index'

const study = {
  id: 's1',
  personId: 'p1',
  studyUid: '2.25.1',
  studyDate: '2026-03-12',
  studyTime: '101500',
  description: 'MRT Schädel (synthetisch)',
  title: null,
  label: 'MRT Schädel (synthetisch)',
  modalities: ['MR'],
  accessionNumber: null,
  institution: 'Synthetisches Institut',
  seriesCount: 3,
  instanceCount: 52,
  frameCount: 52,
  presentationStates: 1,
  sizeBytes: 1048576,
  storagePath: 'library/jonas/imaging/2026-03-12_mrt-schaedel-synthetisch_1a2b3c4d',
  reportCount: 1,
  thumbnailUrl: '/api/v1/imaging/series/ser1/thumbnail',
  createdAt: '2026-03-13T10:00:00Z',
  updatedAt: '2026-03-13T10:00:00Z',
}

describe('imaging library', () => {
  it('declares the module contract', () => {
    expect(imagingModule.id).toBe('imaging')
    expect(imagingModule.nav?.[0]).toMatchObject({ to: '/imaging', group: 'imaging', icon: 'scan' })
    expect(imagingModule.routes?.map((r) => r.path)).toEqual(['imaging', 'imaging/studies/:studyId'])
  })

  it('lists the studies of the active person and publishes the Thea context', async () => {
    const api = installFakeApi({
      'GET /api/v1/imaging/studies': (call) => {
        expect(call.query.get('person_id')).toBe('p1')
        return { items: [study], total: 1 }
      },
    })
    renderApp('/imaging')
    const link = await screen.findByRole('link', { name: 'MRT Schädel (synthetisch)' }, { timeout: 10000 })
    expect(link).toHaveAttribute('href', '/imaging/studies/s1')
    expect(screen.getByText('12.03.2026')).toBeInTheDocument()
    expect(screen.getByText('3 Serien · 52 Bilder')).toBeInTheDocument()
    expect(screen.getByText('1 Befund')).toBeInTheDocument()
    await waitFor(
      () => {
        const call = api.calls.findLast((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'imaging') // last context: the first may precede the list
        expect(call).toBeTruthy()
        expect((call!.body as { screen: string; entities: Array<{ id: string }> }).entities[0].id).toBe('s1')
      },
      { timeout: 10000 },
    )

    // details on the right with the delete action behind a confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(await screen.findByRole('button', { name: 'Untersuchung löschen' })).toBeInTheDocument()
    expect(screen.getByText(study.storagePath)).toHaveAttribute('title', expect.stringContaining('relativ zum Datenordner'))
    fireEvent.click(screen.getByRole('button', { name: 'Untersuchung löschen' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: 'Endgültig löschen' })).toBeInTheDocument()
  })

  it('shows the import panel when there are no studies yet', async () => {
    installFakeApi({ 'GET /api/v1/imaging/studies': () => ({ items: [], total: 0 }) })
    renderApp('/imaging')
    expect(await screen.findByText('Noch keine Bildgebung', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('DICOM importieren')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Ordner wählen/ })).toBeInTheDocument()
    expect(screen.getByText('ZIP-Archiv hierher ziehen')).toBeInTheDocument()
  })

  it('writes a note directly to the chosen study', async () => {
    const api = installFakeApi({ 'GET /api/v1/imaging/studies': () => ({ items: [study], total: 1 }) })
    renderApp('/imaging')
    fireEvent.click(await screen.findByRole('button', { name: 'Details' }, { timeout: 10000 }))
    fireEvent.click(await screen.findByRole('tab', { name: 'Notizen' }))
    const editor = await screen.findByRole('form', { name: 'Neue Notiz' })
    fireEvent.change(within(editor).getByRole('textbox', { name: /Notiz schreiben/ }), { target: { value: 'Synthetische Frage zur Untersuchung' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.path === '/api/v1/notes' && c.method === 'POST')?.body).toMatchObject({ targetType: 'imaging_study', targetId: study.id }))
  })

  it('narrows the studies to a body part with the body filter', async () => {
    const knee = { ...study, id: 's2', studyUid: '2.25.2', label: 'MRT Knie (synthetisch)' }
    const api = installFakeApi({
      'GET /api/v1/imaging/studies': () => ({ items: [study, knee], total: 2 }),
      'GET /api/v1/body/overview': () => makeOverview({ knee: [0, 1], head: 1 }),
      'GET /api/v1/body/refs': () => ({ ids: ['s2'] }),
    })
    renderApp('/imaging?body=knee&side=right')
    expect(await screen.findByRole('link', { name: 'MRT Knie (synthetisch)' }, { timeout: 10000 })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('link', { name: 'MRT Schädel (synthetisch)' })).not.toBeInTheDocument())
    const asked = api.calls.find((c) => c.path === '/api/v1/body/refs')!.query
    expect(Object.fromEntries(asked)).toEqual({ person_id: 'p1', ref_type: 'imaging_study', body_area: 'knee', body_side: 'right' })

    fireEvent.click(screen.getByRole('button', { name: 'Körperfilter Knie · rechts entfernen' }))
    expect(await screen.findByRole('link', { name: 'MRT Schädel (synthetisch)' })).toBeInTheDocument()
  })
})
