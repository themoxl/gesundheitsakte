/** Document detail: deep link from a search hit (?q=&page=) opens the text tab with highlighted matches. */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { findMatches, queryTerms, splitHighlights } from './highlight'
import { fakeDocument } from './testData'

const T = { timeout: 10000 }

const detail = {
  ...fakeDocument({ mime: 'image/png', pageCount: 1, originalFilename: 'foto.png', fileUrl: '/api/v1/documents/d1/file' }),
  pages: [{ pageNo: 1, width: 595, height: 842, textSource: 'ocr', hasText: true, imageUrl: '/api/v1/documents/d1/pages/1/image' }],
}

const text = {
  documentId: 'd1',
  textSource: 'ocr',
  pageCount: 1,
  pages: [{ pageNo: 1, text: 'Synthetisches Labor GmbH\nHämoglobin 14,2 g/dl\nhamoglobin zweite Zeile', words: [], width: 595, height: 842 }],
}

describe('highlight helpers', () => {
  it('matches case- and accent-insensitively and merges overlaps', () => {
    const terms = queryTerms('HAMOGLOBIN gl')
    expect(terms).toEqual(['hamoglobin', 'gl'])
    const value = 'Hämoglobin 14,2 g/dl'
    const ranges = findMatches(value, terms)
    expect(ranges).toEqual([{ start: 0, end: 10 }])
    expect(splitHighlights(value, ranges)).toEqual([
      { text: 'Hämoglobin', mark: true },
      { text: ' 14,2 g/dl', mark: false },
    ])
    expect(findMatches(value, [])).toEqual([])
  })
})

describe('document detail page', { timeout: 30000 }, () => {
  it('opens the text tab from ?q= and marks every match', async () => {
    const api = installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/text': () => text,
    })
    renderApp('/documents/d1?page=1&q=hamoglobin')
    expect(await screen.findByRole('heading', { level: 1, name: 'Synthetischer Laborbefund' }, T)).toBeInTheDocument()
    const marks = await screen.findAllByText(/^h[äa]moglobin$/i, { selector: 'mark' }, T)
    expect(marks).toHaveLength(2)
    expect(screen.getByText('2 Treffer')).toBeInTheDocument()
    expect(document.querySelector('img[src="/api/v1/documents/d1/pages/1/thumb?width=160"]')).toBeTruthy()

    const find = screen.getByRole('textbox', { name: 'Im Text suchen …' })
    await userEvent.clear(find)
    await userEvent.type(find, 'zweite')
    await waitFor(() => expect(screen.getByText('1 Treffer')).toBeInTheDocument(), T)
    await userEvent.click(screen.getByRole('button', { name: 'Seite 1 zeigen (1)' }))

    await waitFor(
      () =>
        expect(
          api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { screen: string }).screen === 'detail'),
        ).toBeTruthy(),
      T,
    )
  })

  it('suggests a kind for a document filed as "other" and applies it', async () => {
    type Suggestion = { kind: string; cues: string[] } | null
    let current: typeof detail & { kindSuggestion: Suggestion } = {
      ...detail,
      kind: 'other',
      kindSuggestion: { kind: 'examination_report', cues: ['Hörtest', 'Audiogramm'] },
    }
    const api = installFakeApi({
      'GET /api/v1/documents/d1': () => current,
      'PATCH /api/v1/documents/d1': () => {
        current = { ...current, kind: 'examination_report', kindSuggestion: null }
        return current
      },
    })
    renderApp('/documents/d1')
    expect(await screen.findByText('Vorschlag: Untersuchungsbefund', { exact: false }, T)).toBeInTheDocument()
    expect(screen.getByText('(erkannt an: Hörtest, Audiogramm)', { exact: false })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Übernehmen' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PATCH')?.body).toEqual({ kind: 'examination_report' }), T)
    expect(await screen.findByText('Als „Untersuchungsbefund“ eingeordnet.', {}, T)).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Übernehmen' })).not.toBeInTheDocument(), T)
  })

  it('marks a kind that was detected automatically', async () => {
    installFakeApi({ 'GET /api/v1/documents/d1': () => ({ ...detail, kind: 'examination_report', kindAuto: true }) })
    renderApp('/documents/d1')
    expect(await screen.findByText('automatisch erkannt', {}, T)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Übernehmen' })).not.toBeInTheDocument()
  })

  it('shows links in the details tab', async () => {
    installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/links/items': () => ({
        items: [
          {
            linkId: 'l1', relation: 'source', direction: 'in', type: 'condition', id: 'c1', label: 'Synthetische Diagnose',
            url: '/conditions/c1', personId: 'p1', exists: true, createdAt: '2026-03-12T10:00:00Z',
          },
        ],
        total: 1,
      }),
    })
    renderApp('/documents/d1')
    const panel = await screen.findByRole('region', { name: 'Verknüpfungen' }, T)
    expect(await within(panel).findByRole('link', { name: 'Synthetische Diagnose' }, T)).toHaveAttribute('href', '/conditions/c1')
    expect(within(panel).getByText('Quelle')).toBeInTheDocument()
  })
})
