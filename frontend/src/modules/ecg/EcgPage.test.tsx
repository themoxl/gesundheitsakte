import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { installFakeApi, type FakeHandler } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import type { EcgExam } from './api'
import type { Analysis, Comment, Trace, TraceData } from './studio'

const NOW = '2026-03-12T10:00:00Z'
const base: EcgExam = {
  id: 'ecg1', personId: 'p1', title: 'EKG Beispiel A', kind: 'resting', performedOn: '2026-03-12',
  heartRateBpm: 75, qtcMs: 412, qtcMethod: 'Beispielmethode', recordedBy: 'Beispielpraxis',
  axisDeg: null, durationMinutes: null, note: null, prMs: null, qrsMs: null, qtMs: null, rhythmText: null,
  findings: 'Synthetischer Befund.\nZweite Zeile.', waveformSampleCount: 0, waveformFilename: null,
  reports: [{ type: 'document', id: 'd1', label: 'Beispielbefund' }], createdAt: NOW, updatedAt: NOW,
  traceCount: 0, reconstructedCount: 0, commentCount: 0,
}
const rows: EcgExam[] = [base, { ...base, id: 'ecg2', title: 'EKG Beispiel B', kind: 'wearable', performedOn: '2025-01-05', heartRateBpm: 68, qtcMs: null, reports: [] }]

// synthetic test signal: a narrow spike every 800 ms on a flat line (not a medical trace)
const time = Array.from({ length: 2500 }, (_, i) => i * 2)
const spikes = time.map((t) => (t % 800 === 200 ? 1.1 : t % 800 === 210 ? -0.2 : 0))
const data: TraceData = { traceId: 't1', fs: 500, timeMs: time, leads: { I: spikes, II: spikes.map((v) => v * 0.6) } }
const trace: Trace = {
  id: 't1', examId: 'ecg1', personId: 'p1', source: 'digitized', label: 'Streifen 1', leads: ['I', 'II'], sampleRateHz: 500,
  sampleCount: 2500, durationMs: 4998, reconstructed: true, documentId: 'd1', pageNo: 1, crop: { x: 0.1, y: 0.2, w: 0.8, h: 0.3 },
  params: { algorithm: 'ga-ecg-digitize/1', paperSpeedMmS: 25, gainMmMv: [10, 10], grid: { pxPerMmX: 11.8, pxPerMmY: 11.8, method: 'detected' }, cropPx: [1475, 400], calibration: [{ heightMm: 10 }], warnings: [] },
  algorithm: 'ga-ecg-digitize/1', quality: 0.93, sourceMeta: {}, commentCount: 0, createdBy: 'u1', createdAt: NOW, updatedAt: NOW,
  analysisSummary: { lead: 'I', version: 'ga-ecg-analysis/1', fs: 500, durationMs: 4998, usableMs: 4998, coverage: 1, beats: 6, hrMean: 75, hrMin: 74, hrMax: 76, rrMeanMs: 800, sdnnMs: 4, rmssdMs: 3, sqi: 0.98 },
}
const analysis: Analysis = {
  traceId: 't1', primary: 'I',
  leads: [{ ...trace.analysisSummary!, rPeaksMs: [200, 1000, 1800, 2600, 3400, 4200], rrMs: [800, 800, 800, 800, 800], rrAtMs: [1000, 1800, 2600, 3400, 4200] }],
}
const preview = {
  id: 'pv1', sha256: 'a'.repeat(64), expiresAt: '2026-03-13T10:10:00Z', purpose: 'ecg.selection', personId: 'p1',
  provider: { id: 'prov1', name: 'LM Studio', kind: 'openai_compatible', model: 'vision-x', isLocal: true, host: '127.0.0.1' },
  method: 'POST', url: 'http://127.0.0.1:1234/v1/chat/completions', task: 'vision', bytes: 2048,
  system: 'Du bist Thea, die Assistentin in der Gesundheitsakte.', messages: [{ role: 'user', text: 'Vom Nutzer ausgewählte Quellen …' }],
  images: [{ label: '[B1] Kurve „Streifen 1“ · Ableitung I · 0–4 s', mime: 'image/png', bytes: 1234, sha256: 'b'.repeat(64), thumbnail: 'data:image/jpeg;base64,/9j/4AAQ' }],
  schema: null, payloadText: '{"model": "vision-x"}', requiresConfirmation: false,
}
const answer = { text: 'Auf [B1] sind gleichmäßige schmale Zacken zu sehen.', model: 'vision-x', provider: 'LM Studio', replaced: false, warning: null, examId: 'ecg1', signature: 'c'.repeat(64) }

function comment(extra: Partial<Comment>): Comment {
  return { id: 'c1', examId: 'ecg1', personId: 'p1', target: 'exam', documentId: null, pageNo: null, shape: null, traceId: null, traceLabel: null, lead: null,
    fromMs: null, toMs: null, kind: 'user', level: 'info', tags: [], text: 'Notiz', createdBy: 'u1', createdAt: NOW, updatedAt: NOW, ...extra }
}

function install(extra: Record<string, FakeHandler> = {}, opts: { traces?: Trace[]; comments?: Comment[]; exam?: Partial<EcgExam> } = {}) {
  const exam = { ...base, ...opts.exam }
  return installFakeApi({
    'GET /api/v1/ecg': () => ({ items: [exam, rows[1]], total: 2 }),
    'GET /api/v1/ecg/ecg1/traces': () => opts.traces ?? [trace],
    'GET /api/v1/ecg/ecg2/traces': () => [],
    'GET /api/v1/ecg/ecg1/comments': () => ({ items: opts.comments ?? [], total: (opts.comments ?? []).length }),
    'GET /api/v1/ecg/ecg2/comments': () => ({ items: [], total: 0 }),
    'GET /api/v1/ecg/ecg1/sources': () => [{ documentId: 'd1', label: 'Beispielbefund', mime: 'image/jpeg', pageCount: 1 }],
    'GET /api/v1/ecg/traces/t1/data': () => data,
    'GET /api/v1/ecg/traces/t1/analysis': () => analysis,
    'GET /api/v1/ecg/comments/tags': () => [{ tag: 'Arzttermin', count: 2 }],
    ...extra,
  })
}

async function openTab(name: RegExp | string) {
  fireEvent.click(await screen.findByRole('tab', { name }, { timeout: 10000 }))
}

describe('Herz & EKG', () => {
  it('keeps archive compact and opens contextual explanations and persistent personal notes', async () => {
    const api = install({
      'GET /api/v1/notes': () => ({ items: [], total: 0 }),
      'POST /api/v1/notes': (call) => ({ id: 'n1', personId: 'p1', ...(call.body as object), version: 1, createdAt: NOW, updatedAt: NOW }),
    })
    renderApp('/ecg/ecg1')
    const collapse = await screen.findByRole('button', { name: 'Archiv einklappen' }, { timeout: 10000 })
    fireEvent.click(collapse)
    expect(screen.queryByRole('table', { name: 'EKG-Archiv' })).not.toBeInTheDocument()
    expect(screen.getByText('Synthetischer Befund.', { exact: false })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Archiv anzeigen' }))
    expect(screen.getByRole('table', { name: 'EKG-Archiv' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'EKG erklärt' }))
    expect(await screen.findByRole('img', { name: /Schematische EKG-Welle/ })).toBeVisible()
    expect(screen.getByText('Schematische Illustration ohne Maßstab; kein persönliches EKG und keine Referenzkurve.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Eigene Notizen öffnen' }))
    fireEvent.change(await screen.findByRole('textbox', { name: /Notiz schreiben/ }), { target: { value: 'Eine Frage für den nächsten Termin' } })
    fireEvent.click(screen.getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/notes')?.body).toMatchObject({ targetType: 'ecg_exam', targetId: 'ecg1', text: 'Eine Frage für den nächsten Termin' }))
  })

  it('supports a keyboard time selection in the curve viewer without pointer dragging', async () => {
    install()
    renderApp('/ecg/ecg1?tab=traces')
    const disclosure = await screen.findByText('Zeitpunkt oder Bereich eingeben', {}, { timeout: 10000 })
    fireEvent.click(disclosure)
    fireEvent.change(screen.getByLabelText('Von (ms)'), { target: { value: '800' } })
    fireEvent.change(screen.getByLabelText('Bis (ms)'), { target: { value: '1800' } })
    const apply = screen.getByRole('button', { name: 'Auswahl setzen' })
    expect(apply).toBeEnabled()
    fireEvent.click(apply)
    expect(document.querySelector('.ecg-selection-bar')).toHaveTextContent(/Auswahl: 0[,.]8 s [–-] 1[,.]8 s/)
  })

  it('shows the journal of the examination day without inventing an examination time', async () => {
    const journalEvent = { id: 'journal1', personId: 'p1', kind: 'sport', title: 'Radfahren Demo', startAt: '2026-03-12T08:00:00Z', endAt: '2026-03-12T09:00:00Z', description: null, tags: [], source: 'manual', sourceRef: null, details: null, documents: [], createdAt: NOW, updatedAt: NOW }
    const api = install({ 'GET /api/v1/journal/events': () => ({ items: [journalEvent, { ...journalEvent, id: 'foreign', title: 'Andere Person', personId: 'p2' }], total: 2 }) })
    renderApp('/ecg/ecg1')
    expect(await screen.findByRole('link', { name: /Radfahren Demo/ }, { timeout: 10000 })).toHaveAttribute('href', '/journal?event=journal1')
    expect(screen.queryByText('Andere Person')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ereignis an diesem Tag erfassen' })).toHaveAttribute('href', '/journal?new=1&date=2026-03-12')
    expect(api.calls.some((call) => call.path === '/api/v1/journal/events' && call.query.get('person_id') === 'p1')).toBe(true)
  })
  it('shows recorded values, links and the comparison without inventing missing values', async () => {
    install({}, { traces: [] })
    renderApp('/ecg/ecg1')
    expect(await screen.findByText('EKG Beispiel B', { selector: 'strong' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText(/Synthetischer Befund\./).textContent).toContain('\nZweite Zeile.')
    expect(screen.getByRole('link', { name: /Beispielbefund/ })).toHaveAttribute('href', '/documents/d1')
    fireEvent.click(screen.getByRole('tab', { name: 'Vergleich' }))
    const table = screen.getByRole('table', { name: 'Vergleich' })
    expect(within(table).getByText('412')).toBeInTheDocument()
    expect(within(table).getByText('68')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('checkbox', { name: /EKG Beispiel B/ }))
    expect(within(table).queryByText('EKG Beispiel B')).not.toBeInTheDocument()
  })

  it('keeps long findings verbatim behind an expandable excerpt, with original and trend shortcuts', async () => {
    const findings = ['Synthetische Überschrift', '', ...Array.from({ length: 10 }, (_, i) => `Testzeile ${i + 1}`), 'Synthetische letzte Zeile'].join('\n')
    install({}, { exam: { findings } })
    renderApp('/ecg/ecg1')
    const expand = await screen.findByRole('button', { name: 'Vollständigen Text anzeigen' }, { timeout: 10000 })
    expect(expand).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByText('Wörtlicher Textauszug')).toBeInTheDocument()
    expect(screen.queryByText(/Synthetische letzte Zeile/)).not.toBeInTheDocument()
    expect(screen.getByText(/Nicht erfasst:/)).toHaveTextContent('PQ-Zeit')
    fireEvent.click(expand)
    expect(screen.getByText(/Synthetische Überschrift/).textContent).toBe(findings)
    fireEvent.click(screen.getByRole('button', { name: 'Text einklappen' }))
    expect(screen.queryByText(/Synthetische letzte Zeile/)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Verläufe zu diesem EKG' })).toHaveAttribute('href', '/trends?date=2026-03-12')
    fireEvent.click(screen.getByRole('button', { name: 'Im EKG ansehen' }))
    expect(await screen.findByRole('tab', { name: /^Original/, selected: true })).toBeInTheDocument()
  })

  it('records an examination with optional metrics and correct person', async () => {
    const api = installFakeApi({ 'GET /api/v1/ecg': () => ({ items: [], total: 0 }), 'POST /api/v1/ecg': (call) => ({ ...base, ...(call.body as object) }) })
    renderApp('/ecg')
    fireEvent.click((await screen.findAllByRole('button', { name: 'EKG erfassen' }, { timeout: 10000 }))[0])
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('Untersuchung'), { target: { value: 'Demo-Kontroll-EKG' } })
    fireEvent.change(within(dialog).getByLabelText('Herzfrequenz (/min)'), { target: { value: '76' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/ecg')?.body).toMatchObject({ personId: 'p1', title: 'Demo-Kontroll-EKG', heartRateBpm: 76, qtcMs: null }))
  })

  it('shows original and reconstruction side by side with one zoom and the reconstruction label', async () => {
    install()
    renderApp('/ecg/ecg1')
    await openTab(/^Kurven/)
    const paper = await screen.findByRole('img', { name: 'EKG-Kurve Streifen 1' }, { timeout: 10000 })
    expect(screen.getByText('rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch')).toBeInTheDocument()
    const original = screen.getByRole('img', { name: 'Original' })
    expect(original).toHaveAttribute('src', '/api/v1/ecg/traces/t1/original?max_side=4000')
    const widthBefore = Number(paper.getAttribute('width'))
    expect(original.style.width).toBe(`${widthBefore}px`) // same time scale: 25 mm/s × zoom
    fireEvent.click(screen.getByRole('button', { name: 'Vergrößern' }))
    const widthAfter = Number(screen.getByRole('img', { name: 'EKG-Kurve Streifen 1' }).getAttribute('width'))
    expect(widthAfter).toBeGreaterThan(widthBefore)
    expect(screen.getByRole('img', { name: 'Original' }).style.width).toBe(`${widthAfter}px`)
    fireEvent.click(screen.getByRole('button', { name: 'Nebeneinander' }))
    expect(screen.getByTestId('ecg-sbs').querySelectorAll('.ecg-scroll')).toHaveLength(2)
    // beat markers from the signal analysis and the provenance with the technical quality
    await waitFor(() => expect(document.querySelector('.ecg-beat')).not.toBeNull())
    fireEvent.click(screen.getByText('Herkunft und Parameter'))
    expect(screen.getByText('93 %')).toBeInTheDocument()
  })

  it('filters the drawn lead, its markers and annotations, and navigates to a selected time window', async () => {
    install({}, { comments: [comment({ target: 'trace', traceId: 't1', traceLabel: 'Streifen 1', lead: 'I', fromMs: 2000, toMs: 4000 })] })
    renderApp('/ecg/ecg1?tab=traces')
    const paper = await screen.findByRole('img', { name: 'EKG-Kurve Streifen 1' }, { timeout: 10000 })
    await waitFor(() => expect(paper.querySelector('.ecg-beat[data-lead="I"]')).not.toBeNull())
    expect(paper.querySelectorAll('.ecg-ink')).toHaveLength(2)
    expect(paper.querySelector('.ecg-range')).not.toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Ableitung II' }))
    expect(screen.getByRole('button', { name: 'Ableitung II' })).toHaveAttribute('aria-pressed', 'true')
    expect(paper.querySelectorAll('.ecg-ink')).toHaveLength(1)
    expect(paper.querySelector('g[data-lead="I"]')).toBeNull()
    expect(paper.querySelector('.ecg-beat')).toBeNull() // no analysis for II in this fixture
    expect(paper.querySelector('.ecg-range')).toBeNull() // comment belonging to I may not move to II
    fireEvent.click(screen.getByRole('button', { name: 'Alle Ableitungen' }))
    expect(paper.querySelectorAll('.ecg-ink')).toHaveLength(2)
    const viewport = screen.getByTestId('ecg-sbs')
    Object.defineProperty(viewport, 'clientWidth', { configurable: true, value: 200 })
    Object.defineProperty(viewport, 'scrollWidth', { configurable: true, value: 500 })
    fireEvent.scroll(viewport)
    const slider = await screen.findByRole('slider', { name: 'Sichtbarer Zeitbereich' })
    fireEvent.change(slider, { target: { value: '1000' } })
    expect(viewport.scrollLeft).toBe(100) // 1 s = 25 mm × 4 px/mm
    expect(slider).toHaveAttribute('aria-valuetext', '1 s – 3 s')
  })

  it('labels the signal analysis as calculated, next to the reported values, without rhythm labels', async () => {
    install()
    renderApp('/ecg/ecg1')
    await openTab('Analyse')
    const table = await screen.findByRole('table', { name: 'Signalanalyse' }, { timeout: 10000 })
    expect(within(table).getByRole('columnheader', { name: 'laut Befund' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'automatisch berechnet (Signalanalyse) – keine Diagnose' })).toBeInTheDocument()
    const hr = within(table).getByRole('row', { name: /Herzfrequenz \(Mittel\)/ })
    expect(within(hr).getByText('75 /min', { selector: 'td:nth-child(2)' })).toBeInTheDocument()
    expect(within(table).getByRole('row', { name: /SDNN/ })).toHaveTextContent('4 ms')
    expect(screen.getByRole('img', { name: 'Herzfrequenz während der Aufzeichnung' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'RR-Tachogramm' })).toBeInTheDocument()
    expect(screen.getByText(/keine Diagnose\. Ohne Rhythmus- oder Krankheitsbezeichnungen/)).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/Sinus|flimmern|Tachykardie|Bradykardie|normal/i)
  })

  it('comments on a curve and on the original page with level and tags', async () => {
    const api = install({ 'POST /api/v1/ecg/ecg1/comments': (call) => comment({ id: 'c9', ...(call.body as object) }) })
    renderApp('/ecg/ecg1')
    await openTab(/^Kurven/)
    fireEvent.click(await screen.findByRole('button', { name: 'Kommentar zur Kurve …' }, { timeout: 10000 }))
    let dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/Kurve „Streifen 1“/)).toBeInTheDocument()
    fireEvent.change(within(dialog).getByLabelText('Stufe'), { target: { value: 'question' } })
    fireEvent.change(within(dialog).getByLabelText('Schlagwörter'), { target: { value: 'Arzttermin, Herzklopfen' } })
    fireEvent.change(within(dialog).getByLabelText('Text'), { target: { value: 'Was sind diese Zacken?' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/ecg/ecg1/comments')?.body).toEqual({
        target: 'trace', traceId: 't1', lead: null, fromMs: null, toMs: null, level: 'question', tags: ['Arzttermin', 'Herzklopfen'], text: 'Was sind diese Zacken?',
      }),
    )
    await openTab(/^Original/)
    fireEvent.click(await screen.findByRole('button', { name: 'Ganze Seite auswählen' }, { timeout: 10000 }))
    fireEvent.click(screen.getByRole('button', { name: 'Kommentar …' }))
    dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Originalseite 1 · Bereich')).toBeInTheDocument()
    fireEvent.change(within(dialog).getByLabelText('Text'), { target: { value: 'Handschrift am Rand' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() =>
      expect(api.calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/ecg/ecg1/comments')[1]?.body).toMatchObject({
        target: 'page', documentId: 'd1', pageNo: 1, shape: { kind: 'rect', x: 0, y: 0, w: 1, h: 1 }, text: 'Handschrift am Rand',
      }),
    )
  })

  it('lists all comments with filters and marks saved AI answers', async () => {
    install({}, {
      comments: [
        comment({ id: 'c1', target: 'page', documentId: 'd1', pageNo: 1, shape: { kind: 'point', x: 0.4, y: 0.4, w: null, h: null }, level: 'question', text: 'Frage zur Seite', tags: ['Arzttermin'] }),
        comment({ id: 'c2', target: 'trace', traceId: 't1', traceLabel: 'Streifen 1', lead: 'II', fromMs: 2000, toMs: 4000, level: 'interesting', text: 'Zeitfenster' }),
        comment({ id: 'c3', kind: 'ai', text: 'Auf [B1] sind Zacken zu sehen.' }),
      ],
    })
    renderApp('/ecg/ecg1?tab=comments')
    const list = await screen.findByRole('list', { name: 'Alle Kommentare' }, { timeout: 10000 })
    expect(within(list).getAllByRole('listitem')).toHaveLength(3)
    expect(within(list).getByText('Kurve „Streifen 1“ · Ableitung II · 2 s – 4 s')).toBeInTheDocument()
    expect(within(list).getByText('KI-Antwort')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Originalseiten/ }))
    expect(within(screen.getByRole('list', { name: 'Alle Kommentare' })).getAllByRole('listitem')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: /Alle Kommentare/ }))
    fireEvent.change(screen.getByLabelText('Art'), { target: { value: 'ai' } })
    expect(within(screen.getByRole('list', { name: 'Alle Kommentare' })).getAllByRole('listitem')).toHaveLength(1)
    fireEvent.change(screen.getByLabelText('Art'), { target: { value: '' } })
    fireEvent.click(within(screen.getByRole('list', { name: 'Alle Kommentare' })).getByText('Kurve „Streifen 1“ · Ableitung II · 2 s – 4 s'))
    expect(await screen.findByRole('tab', { name: /^Kurven/, selected: true })).toBeInTheDocument()
  })

  it('sends a curve window through the AI selection with the egress preview and saves the answer as KI comment', async () => {
    const api = install({
      'POST /api/v1/ecg/ai/preview': () => preview,
      'POST /api/v1/ecg/ai/ask': () => answer,
      'POST /api/v1/ecg/ecg1/comments': (call) => comment({ id: 'c7', ...(call.body as object) }),
    })
    renderApp('/ecg/ecg1')
    await openTab(/^Kurven/)
    fireEvent.click(await screen.findByRole('button', { name: 'Zur KI-Auswahl' }, { timeout: 10000 }))
    await openTab('KI-Auswahl (1)')
    const basket = await screen.findByRole('list', { name: 'KI-Auswahl' })
    expect(within(basket).getByText('Streifen 1')).toBeInTheDocument()
    expect(within(basket).getByText('rekonstruiert aus Scan')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Deine Frage' }), { target: { value: 'Was ist hier zu sehen?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Vorschau' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Ausgangsvorschau')).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/ecg/ai/ask')).toBe(false)
    expect(api.calls.find((c) => c.path === '/api/v1/ecg/ai/preview')!.body).toEqual({
      personId: 'p1', examId: 'ecg1', question: 'Was ist hier zu sehen?', includeMeasurements: true, includeAnalysis: true, includeComments: true,
      items: [{ kind: 'trace', traceId: 't1', lead: null, fromMs: 0, toMs: 4998 }],
    })
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Senden' }, { timeout: 10000 }))
    expect(await screen.findByText(answer.text)).toBeInTheDocument()
    expect(screen.getByText('KI-Antwort – keine Diagnose')).toBeInTheDocument()
    expect(api.calls.find((c) => c.path === '/api/v1/ecg/ai/ask')!.body).toEqual({ previewId: 'pv1', sha256: preview.sha256 })
    fireEvent.click(screen.getByRole('button', { name: 'Als Kommentar speichern' }))
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/ecg/ecg1/comments')?.body).toEqual({
        kind: 'ai', text: answer.text, aiSignature: answer.signature, level: 'info', tags: ['KI'],
      }),
    )
    expect(await screen.findByRole('button', { name: 'Als Kommentar gespeichert' })).toBeDisabled()
  })

  it('translates a selected region of the original: preview first, then save', async () => {
    const result = { trace: null, data, source: 'digitized', quality: 0.91, params: {}, warnings: ['gain_assumed'], analysis: [trace.analysisSummary] }
    const api = install({
      'POST /api/v1/ecg/ecg1/traces/digitize': (call) => ((call.body as { save: boolean }).save ? { ...result, trace } : result),
    }, { traces: [] })
    renderApp('/ecg/ecg1')
    await openTab(/^Original/)
    fireEvent.click(await screen.findByRole('button', { name: 'Ganze Seite auswählen' }, { timeout: 10000 }))
    fireEvent.click(screen.getByRole('button', { name: 'Übersetzen …' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Speichern' })).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Namen der Ableitungen'), { target: { value: 'I, II' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Vorschau berechnen' }))
    expect(await within(dialog).findByText('technische Qualität 91 %')).toBeInTheDocument()
    expect(within(dialog).getByText('Keine Eichzacke gefunden – 10 mm/mV angenommen.')).toBeInTheDocument()
    expect(within(dialog).getByRole('img', { name: 'EKG-Kurve Vorschau' })).toBeInTheDocument()
    const first = api.calls.find((c) => c.path === '/api/v1/ecg/ecg1/traces/digitize')!.body
    expect(first).toMatchObject({ documentId: 'd1', pageNo: 1, crop: { x: 0, y: 0, w: 1, h: 1 }, paperSpeed: 25, gain: null, bands: null, leads: ['I', 'II'], save: false })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(api.calls.filter((c) => c.path === '/api/v1/ecg/ecg1/traces/digitize')[1]?.body).toMatchObject({ save: true }))
    expect(await screen.findByRole('tab', { name: /^Kurven/, selected: true })).toBeInTheDocument()
  })

  it('reads only for members with read access: no write actions, the CSV download stays', async () => {
    const csv: Trace = { ...trace, id: 't2', source: 'csv', label: 'demo.csv', reconstructed: false, documentId: null, pageNo: null, crop: null, params: { format: 'ga-csv-v1' }, sourceMeta: { filename: 'demo.csv' } }
    installFakeApi({
      'GET /api/v1/persons': () => ({ items: [{ id: 'p1', displayName: 'Demo Kind', slug: 'demo-kind', birthDate: null, sexForReference: null, bloodGroup: null, color: 'person-2', emergencyContacts: [], notes: null, localOnly: false, sortOrder: 0, dataVersion: 1, createdAt: NOW, updatedAt: NOW, canWrite: false }], total: 1 }),
      'GET /api/v1/ecg': () => ({ items: [{ ...base, waveformSampleCount: 2500, waveformFilename: 'demo.csv', traceCount: 1 }], total: 1 }),
      'GET /api/v1/ecg/ecg1/traces': () => [csv],
      'GET /api/v1/ecg/ecg1/comments': () => ({ items: [], total: 0 }),
      'GET /api/v1/ecg/traces/t2/data': () => ({ ...data, traceId: 't2' }),
      'GET /api/v1/ecg/traces/t2/analysis': () => ({ ...analysis, traceId: 't2' }),
    })
    renderApp('/ecg/ecg1?tab=traces')
    expect(await screen.findByRole('img', { name: 'EKG-Kurve demo.csv' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Original-CSV herunterladen' })).toHaveAttribute('href', '/api/v1/ecg/ecg1/waveform/file')
    expect(screen.queryByRole('img', { name: 'Original' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Kommentar zur Kurve/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Smartwatch-Export/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zur KI-Auswahl' })).toBeEnabled()
  })
})
