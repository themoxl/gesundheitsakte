import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { installFakeApi, type FakeCall } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { clearFrameCache } from './api'

const series = (id: string, number: number, label: string, orientation: string, frameCount: number, modality = 'MR') => ({
  id,
  studyId: 's1',
  personId: 'p1',
  seriesUid: `2.25.${number}`,
  seriesNumber: number,
  description: label,
  label,
  modality,
  bodyPart: 'HEAD',
  orientation,
  frameCount,
  instanceCount: frameCount,
  rows: 4,
  columns: 4,
  pixelSpacing: [1, 1],
  sliceThickness: 4,
  windowCenter: 600,
  windowWidth: 1200,
  voiFunction: 'LINEAR',
  windows: [{ center: 600, width: 1200, function: 'LINEAR', explanation: 'STANDARD' }],
  photometric: 'MONOCHROME2',
  transferSyntax: 'Explicit VR Little Endian',
  compressed: false,
  sortMode: 'instance',
  thumbnailUrl: `/api/v1/imaging/series/${id}/thumbnail`,
  createdAt: '2026-03-13T10:00:00Z',
})

const study = {
  id: 's1',
  personId: 'p1',
  studyUid: '2.25.1',
  studyDate: '2026-03-12',
  studyTime: null,
  description: 'MRT Schädel (synthetisch)',
  title: null,
  label: 'MRT Schädel (synthetisch)',
  modalities: ['MR'],
  accessionNumber: null,
  institution: 'Synthetisches Institut',
  seriesCount: 2,
  instanceCount: 8,
  frameCount: 8,
  presentationStates: 0,
  sizeBytes: 4096,
  storagePath: 'library/jonas/imaging/2026-03-12_mrt-schaedel-synthetisch_1a2b3c4d',
  reportCount: 1,
  thumbnailUrl: null,
  createdAt: '2026-03-13T10:00:00Z',
  updatedAt: '2026-03-13T10:00:00Z',
  series: [series('loc', 1, 'Localizer', 'mixed', 3), series('t2', 2, 'T2 tra', 'axial', 5)],
}

function frameResponse(call: FakeCall): Response {
  const [, , , , , seriesId, , index] = call.path.split('/')
  const values = new Float32Array(16).map((_v, i) => i * 100)
  return new Response(values.buffer, {
    status: 200,
    headers: {
      'Content-Type': 'application/octet-stream',
      'X-Width': '4',
      'X-Height': '4',
      'X-Spacing-X': '1',
      'X-Spacing-Y': '1',
      'X-Center': '600',
      'X-Window': '1200',
      'X-VOI': 'LINEAR',
      'X-Inverted': '0',
      'X-Plane': 'axial',
      'X-Left': 'R',
      'X-Right': 'L',
      'X-Top': 'A',
      'X-Bottom': 'P',
      'X-Index': index,
      'X-Count': '5',
      'X-Instance-Number': String(Number(index) + 1),
      'X-Sop-Uid': `sop-${seriesId}-${index}`,
      'X-Frame': '0',
    },
  })
}

// shared egress preview (AiPreviewRead from @/core/ai) as returned by POST /api/v1/imaging/ai/preview
const preview = {
  id: 'pv1',
  sha256: 'a'.repeat(64),
  expiresAt: '2026-03-13T10:10:00Z',
  purpose: 'imaging.slices',
  personId: 'p1',
  provider: { id: 'prov1', name: 'LM Studio', kind: 'openai_compatible', model: 'vision-x', isLocal: true, host: '127.0.0.1' },
  method: 'POST',
  url: 'http://127.0.0.1:1234/v1/chat/completions',
  task: 'vision',
  bytes: 2048,
  system: 'Du bist Thea, die Assistentin in der Gesundheitsakte.',
  messages: [{ role: 'user', text: 'Vom Nutzer ausgewählte Quellen: Untersuchung …' }],
  images: [
    { label: '[B1] Serie 2 · T2 tra · Schicht 3/5', mime: 'image/png', bytes: 1234, sha256: 'b'.repeat(64), thumbnail: 'data:image/jpeg;base64,/9j/4AAQ' },
  ],
  schema: null,
  payloadText: '{"model": "vision-x"}',
  requiresConfirmation: false,
}

const answer = {
  text: 'Auf [B1] ist eine axiale Schicht zu sehen.',
  model: 'vision-x',
  provider: 'LM Studio',
  replaced: false,
  warning: null,
  studyId: 's1',
  signature: 'sig-answer',
  aiModel: 'LM Studio · vision-x',
  points: [] as Array<{ seriesId: string; index: number; sopUid: string | null; frame: number | null; x: number; y: number; title: string; text: string; signature: string }>,
}

/** jsdom has no layout: give the image stage a size so clicks land on the image. */
function stageSize(width: number, height: number) {
  const proto = HTMLElement.prototype // shadows Element.prototype's getters; deleting restores them
  Object.defineProperty(proto, 'clientWidth', { configurable: true, get() { return (this as HTMLElement).classList.contains('img-stage') ? width : 0 } })
  Object.defineProperty(proto, 'clientHeight', { configurable: true, get() { return (this as HTMLElement).classList.contains('img-stage') ? height : 0 } })
  return () => {
    delete (proto as unknown as Record<string, unknown>).clientWidth
    delete (proto as unknown as Record<string, unknown>).clientHeight
  }
}

const NOW = '2026-03-13T10:00:00Z'

interface FakeComment {
  id: string
  studyId: string
  personId: string
  seriesId: string | null
  seriesLabel: string | null
  scope: string
  fromIndex: number | null
  toIndex: number | null
  sopUid: string | null
  frame: number | null
  shape: { kind: string; x: number; y: number; w?: number | null; h?: number | null } | null
  level: string
  tags: string[]
  text: string
  title: string | null
  kind: string
  aiModel: string | null
  aiSignature?: string | null
  createdBy: null
  createdAt: string
  updatedAt: string
}

/** Small stateful fake of the review endpoints (synthetic data only). */
function reviewBackend() {
  const label = (id: string | null) => study.series.find((s) => s.id === id)?.label ?? null
  const state = {
    marks: [] as Array<Record<string, unknown>>,
    comments: [
      {
        id: 'c1', studyId: 's1', personId: 'p1', seriesId: 't2', seriesLabel: 'T2 tra', scope: 'slice', fromIndex: 2, toIndex: 2,
        sopUid: 'sop-t2-2', frame: 0, shape: { kind: 'point', x: 0.5, y: 0.5, w: null, h: null }, level: 'interesting', tags: ['Vergleich'],
        text: 'Synthetischer Kommentar', title: 'Vergleichsstelle', kind: 'user', aiModel: null, createdBy: null, createdAt: NOW, updatedAt: NOW,
      },
      {
        id: 'c2', studyId: 's1', personId: 'p1', seriesId: null, seriesLabel: null, scope: 'study', fromIndex: null, toIndex: null,
        sopUid: null, frame: null, shape: null, level: 'question', tags: [], text: 'Frage zur ganzen Untersuchung', title: null, kind: 'user', aiModel: null, createdBy: null,
        createdAt: NOW, updatedAt: NOW,
      },
    ] as FakeComment[],
    checklist: [] as Array<Record<string, unknown>>,
    summary: '',
    exportedAt: null as string | null,
    viewed: new Map<string, Set<number>>(),
  }
  let counter = 0
  const progressFor = (s: (typeof study.series)[number]) => {
    const seen = [...(state.viewed.get(s.id) ?? new Set<number>())].sort((a, b) => a - b)
    const count = seen.length
    return {
      seriesId: s.id, frameCount: s.frameCount, viewedCount: count, status: count === 0 ? 'unseen' : count >= s.frameCount ? 'complete' : 'viewed',
      viewed: seen.map((i) => [i, i]), firstViewedAt: null, lastViewedAt: null, completedAt: null,
    }
  }
  const progress = () => {
    const items = study.series.map(progressFor)
    return {
      studyId: 's1', series: items, seriesTotal: items.length, seriesViewed: items.filter((i) => i.status !== 'unseen').length,
      seriesComplete: items.filter((i) => i.status === 'complete').length, framesTotal: 8, framesViewed: items.reduce((n, i) => n + i.viewedCount, 0),
    }
  }
  const review = () => ({
    studyId: 's1', summary: state.summary, summaryUpdatedAt: state.summary ? NOW : null, exportedAt: state.exportedAt, importedAt: null,
    lastChangeAt: NOW, changedSinceExport: state.exportedAt === null, markCount: state.marks.length, commentCount: state.comments.length,
    checklistTotal: state.checklist.length, checklistOpen: state.checklist.filter((i) => i.answer === 'open').length,
  })
  const handlers: Record<string, (call: FakeCall) => unknown> = {
    'GET /api/v1/imaging/studies/s1/marks': () => ({ items: state.marks, total: state.marks.length }),
    'POST /api/v1/imaging/studies/s1/marks': (call) => {
      const body = call.body as { seriesId: string; index: number; sopUid: string | null }
      const mark = {
        id: `m${++counter}`, studyId: 's1', seriesId: body.seriesId, index: body.index, sopUid: body.sopUid, frame: 0,
        seriesLabel: label(body.seriesId), seriesNumber: 2, frameCount: 5, commentCount: 0, commentPreview: null, createdAt: NOW,
      }
      state.marks.push(mark)
      return mark
    },
    'DELETE /api/v1/imaging/marks/*': (call) => {
      state.marks = state.marks.filter((m) => m.id !== call.path.split('/').pop())
      return new Response(null, { status: 204 })
    },
    'GET /api/v1/imaging/studies/s1/comments': () => ({ items: state.comments, total: state.comments.length }),
    'POST /api/v1/imaging/studies/s1/comments': (call) => {
      const body = call.body as Partial<FakeComment>
      const comment: FakeComment = {
        id: `c${++counter + 10}`, studyId: 's1', personId: 'p1', seriesId: body.seriesId ?? null, seriesLabel: label(body.seriesId ?? null),
        scope: body.scope ?? 'slice', fromIndex: body.fromIndex ?? null, toIndex: body.toIndex ?? body.fromIndex ?? null, sopUid: body.sopUid ?? null,
        frame: body.frame ?? null, shape: body.shape ?? null, level: body.level ?? 'info', tags: body.tags ?? [], text: body.text ?? '',
        title: body.title ?? null, kind: body.kind ?? 'user', aiModel: body.aiModel ?? null, createdBy: null, createdAt: NOW, updatedAt: NOW,
      }
      state.comments.push(comment)
      return comment
    },
    'GET /api/v1/imaging/comment-tags': () => [{ tag: 'Vergleich', count: 1 }, { tag: 'Termin', count: 1 }],
    'GET /api/v1/imaging/studies/s1/checklist': () => ({ items: state.checklist, total: state.checklist.length }),
    'PUT /api/v1/imaging/studies/s1/checklist': (call) => {
      const items = (call.body as { items: Array<{ id?: string | null; question: string; hint?: string }> }).items
      state.checklist = items.map((q, position) => {
        const old = state.checklist.find((i) => i.id === q.id)
        return {
          id: q.id ?? `q${++counter}`, studyId: 's1', position, question: q.question, hint: q.hint ?? '',
          answer: old?.answer ?? 'open', note: old?.note ?? '', answeredAt: null, updatedAt: NOW,
        }
      })
      return { items: state.checklist, total: state.checklist.length }
    },
    'PATCH /api/v1/imaging/checklist-items/*': (call) => {
      const item = state.checklist.find((i) => i.id === call.path.split('/').pop())!
      Object.assign(item, call.body as object)
      return item
    },
    'GET /api/v1/imaging/checklist-templates': () => ({
      items: [
        {
          id: 'default', personId: null, name: 'Durchsicht vorbereiten', builtin: true, updatedAt: null,
          questions: [
            { id: 'default-1', question: 'Welche Frage soll die Untersuchung klären?', hint: 'Anlass in eigenen Worten.' },
            { id: 'default-2', question: 'Welche Bilder möchte ich beim Termin zeigen?', hint: '' },
          ],
        },
      ],
      total: 1,
    }),
    'POST /api/v1/imaging/checklist-templates': (call) => ({ id: `t${++counter}`, personId: 'p1', builtin: false, updatedAt: NOW, ...(call.body as object) }),
    'GET /api/v1/imaging/studies/s1/progress': () => progress(),
    'POST /api/v1/imaging/series/*': (call) => {
      const seriesId = call.path.split('/')[5]
      const set = state.viewed.get(seriesId) ?? new Set<number>()
      for (const index of (call.body as { indices: number[] }).indices) set.add(index)
      state.viewed.set(seriesId, set)
      return progressFor(study.series.find((s) => s.id === seriesId)!)
    },
    'GET /api/v1/imaging/studies/s1/review': () => review(),
    'PUT /api/v1/imaging/studies/s1/review/summary': (call) => {
      state.summary = (call.body as { summary: string }).summary
      return review()
    },
    'POST /api/v1/imaging/studies/s1/review/export': () => {
      state.exportedAt = '2026-03-14T09:30:00Z'
      return { format: 'gesundheitsakte.imaging-review', version: 1, exportedAt: state.exportedAt, study: { studyUid: '2.25.1', label: 'x', studyDate: null }, series: [], marks: [], comments: [], checklist: [], progress: [], summary: null }
    },
    'POST /api/v1/imaging/studies/s1/review/import': () => ({
      marks: { added: 1, updated: 0, unchanged: 0 }, comments: { added: 2, updated: 1, unchanged: 3 }, checklist: { added: 0, updated: 0, unchanged: 0 },
      progress: { added: 0, updated: 0, unchanged: 0 }, summary: { added: 0, updated: 0, unchanged: 0 }, skipped: 0, review: review(),
    }),
  }
  return { state, handlers }
}

function install(overrides: Record<string, (call: FakeCall) => unknown> = {}) {
  const backend = reviewBackend()
  const api = installFakeApi({
    'GET /api/v1/imaging/studies/s1': () => study,
    'GET /api/v1/imaging/studies/s1/links': () => ({
      items: [
        { linkId: 'l1', relation: 'imaging_study', direction: 'in', type: 'procedure', id: 'pr1', label: 'procedure', url: null, available: false },
        { linkId: 'l2', relation: 'report', direction: 'out', type: 'document', id: 'd1', label: 'Befund MRT', url: '/documents/d1', available: true },
      ],
      total: 2,
    }),
    'GET /api/v1/imaging/series/*': (call) => {
      if (call.path.includes('/frames/')) return frameResponse(call)
      if (call.path.endsWith('/info')) {
        return {
          series: study.series[1],
          index: Number(call.query.get('index')),
          instanceNumber: 3,
          sopUid: 'sop',
          frame: 0,
          tags: [{ tag: '(0008,0060)', keyword: 'Modality', value: 'MR' }],
        }
      }
      return new Response('{}', { status: 404 })
    },
    'GET /api/v1/documents': () => ({ items: [], total: 0 }),
    'GET /api/v1/documents/d1/text': () => ({ documentId: 'd1', textSource: 'text_layer', pageCount: 1, pages: [{ pageNo: 1, text: 'Synthetischer Befundtext', words: [] }] }),
    'POST /api/v1/imaging/ai/preview': () => preview,
    'POST /api/v1/imaging/ai/ask': () => answer,
    ...backend.handlers,
    ...overrides,
  })
  return { ...api, state: backend.state }
}

async function openViewer() {
  renderApp('/imaging/studies/s1')
  await screen.findByTestId('slice-number', {}, { timeout: 10000 })
  await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5'))
}

const tab = (name: RegExp | string) => screen.getByRole('tab', { name })

beforeEach(() => {
  clearFrameCache()
  localStorage.clear()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('imaging viewer', () => {
  it('supports separate study and series notes', async () => {
    const api = install()
    await openViewer()
    fireEvent.click(tab('Notizen'))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'imaging_study' && c.query.get('target_id') === 's1')).toBe(true))
    fireEvent.change(await screen.findByRole('combobox', { name: 'Notizen zu' }), { target: { value: 'series' } })
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'imaging_series' && c.query.get('target_id') === 't2')).toBe(true))
  })
  it('shows the compact series list, scrolls slices with keys and slider, draws comment markers', async () => {
    const api = install()
    renderApp('/imaging/studies/s1')
    const list = await screen.findByRole('list', { name: 'Serien' }, { timeout: 10000 })
    expect(within(list).getByText('Localizer')).toBeInTheDocument()
    // T2 is chosen first (DICOM-Viewer startingSeries), middle slice
    expect(within(list).getByRole('button', { name: /T2 tra/ })).toHaveAttribute('aria-current', 'true')
    expect(await screen.findByTestId('slice-number')).toHaveTextContent('3 / 5')
    expect(await screen.findByRole('button', { name: 'Punkt 1' })).toBeInTheDocument()

    fireEvent.keyDown(document.body, { key: 'ArrowDown' })
    expect(screen.getByTestId('slice-number')).toHaveTextContent('4 / 5')
    fireEvent.keyDown(document.body, { key: 'Home' })
    expect(screen.getByTestId('slice-number')).toHaveTextContent('1 / 5')
    fireEvent.change(screen.getByRole('slider', { name: 'Schicht' }), { target: { value: '5' } })
    expect(screen.getByTestId('slice-number')).toHaveTextContent('5 / 5')
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/t2/frames/4')).toBe(true))

    // tool shortcuts
    fireEvent.keyDown(document.body, { key: 'f' })
    expect(screen.getByRole('button', { name: 'Fensterung (F)' })).toHaveAttribute('aria-pressed', 'true')

    // other series: click, quick switcher, Shift+arrow
    fireEvent.click(within(list).getByRole('button', { name: /Localizer/ }))
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('2 / 3'))
    fireEvent.change(screen.getByRole('combobox', { name: 'Serie wählen' }), { target: { value: 't2' } })
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('5 / 5')) // position kept per series
    fireEvent.keyDown(document.body, { key: 'ArrowUp', shiftKey: true })
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('2 / 3'))

    await waitFor(
      () => expect(api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'imaging')).toBeTruthy(),
      { timeout: 10000 },
    )
  })

  it('gives the viewer its own left sidebar instead of the global menu; the library keeps the menu', async () => {
    install()
    await openViewer()
    const sidebar = document.getElementById('app-left-sidebar')!
    const area = within(sidebar).getByRole('navigation', { name: 'Bildgebung – Serien' })
    expect(within(area).getByRole('link', { name: 'Alle Untersuchungen' })).toHaveAttribute('href', '/imaging')
    expect(within(sidebar).getByRole('list', { name: 'Serien' })).toBeInTheDocument()
    expect(within(sidebar).getByText('MRT Schädel (synthetisch)')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Menü' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Serien', hidden: true })).toHaveClass('area-nav-trigger') // phone: opens the drawer

    fireEvent.click(within(sidebar).getByRole('button', { name: 'Alle Bereiche' }))
    expect(within(sidebar).getByRole('navigation', { name: 'Menü' })).toBeInTheDocument()
    expect(within(sidebar).queryByRole('list', { name: 'Serien' })).not.toBeInTheDocument()
    fireEvent.click(within(sidebar).getByRole('button', { name: 'Bildgebung' }))
    expect(await within(sidebar).findByRole('list', { name: 'Serien' })).toBeInTheDocument()
    expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5') // the viewer stayed where it was
  })

  it('library page keeps the global menu', async () => {
    install({ 'GET /api/v1/imaging/studies': () => ({ items: [], total: 0 }) })
    renderApp('/imaging')
    expect(await screen.findByRole('navigation', { name: 'Menü' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Alle Bereiche' })).not.toBeInTheDocument()
  })

  it('series list: list/grid view, collapse and arrow-key focus without scrolling slices', async () => {
    install()
    await openViewer()
    const list = screen.getByRole('list', { name: 'Serien' })
    expect(list).toHaveAttribute('data-view', 'list')
    fireEvent.click(screen.getByRole('button', { name: 'Als Vorschaubilder' }))
    expect(screen.getByRole('list', { name: 'Serien' })).toHaveAttribute('data-view', 'grid')
    expect(JSON.parse(localStorage.getItem('gesundheitsakte.imaging.series.v1') ?? '{}')).toMatchObject({ view: 'grid' })

    const t2 = within(screen.getByRole('list', { name: 'Serien' })).getByRole('button', { name: /T2 tra/ })
    expect(t2).toHaveAttribute('tabindex', '0')
    t2.focus()
    fireEvent.keyDown(t2, { key: 'ArrowLeft' })
    const loc = within(screen.getByRole('list', { name: 'Serien' })).getByRole('button', { name: /Localizer/ })
    expect(loc).toHaveFocus()
    expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5') // the list keeps the arrow keys

    const toggle = screen.getByRole('button', { name: /^Serien\s*2$/, expanded: true })
    fireEvent.click(toggle)
    expect(screen.queryByRole('list', { name: 'Serien' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Serien\s*2$/, expanded: false })).toBeInTheDocument()
    expect(screen.getByText('S 2 · T2 tra')).toBeInTheDocument()
  })

  it('has all review tabs; Befund shows links and saves the own summary', async () => {
    const api = install()
    await openViewer()
    for (const name of [/^Info$/, /^Markiert/, /^Kommentare/, /^Checkliste/, /^Durchsicht/, /^Befund$/, /^KI$/]) {
      expect(tab(name)).toBeInTheDocument()
    }
    expect(await screen.findByText('(0008,0060)')).toBeInTheDocument()

    fireEvent.click(tab('Befund'))
    expect(await screen.findByText('Nicht verfügbar')).toBeInTheDocument()
    expect(screen.getByText('Befund MRT')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Befundtext anzeigen'))
    expect(await screen.findByText('Synthetischer Befundtext')).toBeInTheDocument()

    const summary = screen.getByRole('textbox', { name: 'Deine Worte zur Untersuchung' })
    fireEvent.change(summary, { target: { value: 'Meine synthetische Zusammenfassung' } })
    fireEvent.click(within(summary.closest('form')!).getByRole('button', { name: 'Speichern' }))
    await waitFor(() =>
      expect(api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/imaging/studies/s1/review/summary')?.body).toEqual({
        summary: 'Meine synthetische Zusammenfassung',
      }),
    )
  })

  it('marks the current slice with X, lists it and jumps back to it', async () => {
    const api = install()
    await openViewer()
    fireEvent.keyDown(document.body, { key: 'x' })
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/marks')).toBe(true))
    const post = api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/marks')!
    expect(post.body).toEqual({ seriesId: 't2', index: 2, sopUid: 'sop-t2-2', frame: 0 })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Markierung entfernen (X)' })).toHaveAttribute('aria-pressed', 'true'))
    expect(tab(/^Markiert/)).toHaveTextContent('1')

    fireEvent.keyDown(document.body, { key: 'End' })
    expect(screen.getByTestId('slice-number')).toHaveTextContent('5 / 5')
    fireEvent.click(tab(/^Markiert/))
    const marks = await screen.findByRole('list', { name: 'Markierte Bilder' })
    fireEvent.click(within(marks).getByRole('button', { name: /T2 tra.*Schicht 3 \/ 5/ }))
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5'))

    fireEvent.click(within(marks).getByRole('button', { name: 'Markierung entfernen' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'DELETE' && c.path.startsWith('/api/v1/imaging/marks/'))).toBe(true))
  })

  it('creates comments with scope, level and tags; filters "Zu diesem Bild" and "Alle Kommentare"', async () => {
    const api = install()
    await openViewer()
    fireEvent.click(tab(/^Kommentare/))
    const here = await screen.findByRole('list', { name: 'Zu diesem Bild' })
    expect(within(here).getByText('Synthetischer Kommentar')).toBeInTheDocument()
    expect(within(here).getByText('Frage zur ganzen Untersuchung')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Kommentar (C)' }))
    const form = await screen.findByRole('form', { name: 'Neuer Kommentar' })
    fireEvent.change(within(form).getByRole('combobox', { name: 'Gültig für' }), { target: { value: 'range' } })
    fireEvent.change(within(form).getByRole('spinbutton', { name: 'Von Schicht' }), { target: { value: '2' } })
    fireEvent.change(within(form).getByRole('spinbutton', { name: 'Bis Schicht' }), { target: { value: '4' } })
    fireEvent.change(within(form).getByRole('combobox', { name: 'Stufe' }), { target: { value: 'question' } })
    fireEvent.change(within(form).getByRole('textbox', { name: 'Kommentar' }), { target: { value: 'Bereich ansehen' } })
    fireEvent.click(within(form).getByRole('button', { name: '+ Termin' }))
    fireEvent.click(within(form).getByRole('button', { name: 'Kommentar speichern' }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')).toBe(true))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')!.body).toMatchObject({
      scope: 'range',
      seriesId: 't2',
      fromIndex: 1,
      toIndex: 3,
      level: 'question',
      tags: ['Termin'],
      text: 'Bereich ansehen',
      shape: null,
    })
    expect(await within(screen.getByRole('list', { name: 'Zu diesem Bild' })).findByText('Bereich ansehen')).toBeInTheDocument()

    // slice 5 is outside the slice comment and the range: only the study comment applies there
    fireEvent.keyDown(document.body, { key: 'End' })
    await waitFor(() => expect(within(screen.getByRole('list', { name: 'Zu diesem Bild' })).queryByText('Synthetischer Kommentar')).not.toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: /Alle Kommentare/ }))
    const all = screen.getByRole('list', { name: 'Alle Kommentare' })
    expect(within(all).getAllByRole('listitem')).toHaveLength(3)
    fireEvent.change(screen.getByRole('combobox', { name: 'Nach Stufe filtern' }), { target: { value: 'question' } })
    expect(within(screen.getByRole('list', { name: 'Alle Kommentare' })).getAllByRole('listitem')).toHaveLength(2)
    fireEvent.change(screen.getByRole('combobox', { name: 'Nach Tag filtern' }), { target: { value: 'Termin' } })
    expect(within(screen.getByRole('list', { name: 'Alle Kommentare' })).getAllByRole('listitem')).toHaveLength(1)
  })

  it('checklist: starts from the neutral template, answers, and the builder reorders and adds questions', async () => {
    const api = install()
    await openViewer()
    fireEvent.click(tab(/^Checkliste/))
    const start = await screen.findByRole('button', { name: 'Vorlage „Durchsicht vorbereiten“ übernehmen' })
    await waitFor(() => expect(start).toBeEnabled())
    fireEvent.click(start)
    const questions = await screen.findByRole('list', { name: 'Fragen der Checkliste' })
    expect(within(questions).getAllByRole('listitem')).toHaveLength(2)
    const first = within(questions).getAllByRole('radiogroup')[0]
    fireEvent.click(within(first).getByRole('radio', { name: 'ja' }))
    await waitFor(() => expect(api.calls.find((c) => c.method === 'PATCH')?.body).toEqual({ answer: 'yes' }))
    await waitFor(() => expect(tab(/^Checkliste/)).toHaveTextContent('1/2'))

    fireEvent.click(screen.getByRole('button', { name: 'Fragen bearbeiten' }))
    fireEvent.click(screen.getByRole('button', { name: 'Frage 2 nach oben' }))
    fireEvent.click(screen.getByRole('button', { name: 'Eigene Frage' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Frage 3' }), { target: { value: 'Eigene synthetische Frage' } })
    fireEvent.click(screen.getByRole('button', { name: 'Änderungen übernehmen' }))
    await waitFor(() => expect(api.calls.filter((c) => c.method === 'PUT' && c.path.endsWith('/checklist'))).toHaveLength(2))
    const put = api.calls.filter((c) => c.method === 'PUT' && c.path.endsWith('/checklist'))[1].body as { items: Array<{ id: string | null; question: string }> }
    expect(put.items.map((i) => i.question)).toEqual([
      'Welche Bilder möchte ich beim Termin zeigen?',
      'Welche Frage soll die Untersuchung klären?',
      'Eigene synthetische Frage',
    ])
    expect(put.items[1].id).toBeTruthy() // kept question keeps its id (and answer)
    expect(await screen.findByRole('list', { name: 'Fragen der Checkliste' })).toBeInTheDocument()
  })

  it('records viewed slices and shows the review progress; backs up and loads the notes', async () => {
    const api = install()
    const createUrl = vi.fn(() => 'blob:review')
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    await openViewer()
    // switching the series sends the slices seen so far
    fireEvent.click(within(screen.getByRole('list', { name: 'Serien' })).getByRole('button', { name: /Localizer/ }))
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/imaging/series/t2/progress')).toBe(true))
    expect(api.calls.find((c) => c.path === '/api/v1/imaging/series/t2/progress')!.body).toEqual({ indices: [2] })

    fireEvent.click(tab(/^Durchsicht/))
    const perSeries = await screen.findByRole('list', { name: 'Fortschritt je Serie' })
    await waitFor(() => expect(within(perSeries).getByText('1/5')).toBeInTheDocument())
    expect(screen.getByText(/Teilweise angesehen: S 2 · T2 tra \(1 von 5\)/)).toBeInTheDocument()
    expect(screen.getByTestId('last-backup')).toHaveTextContent('Noch nicht gesichert.')

    fireEvent.click(screen.getByRole('button', { name: 'Sichern (JSON)' }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(createUrl).toHaveBeenCalled()
    await waitFor(() => expect(screen.getByTestId('last-backup')).toHaveTextContent(/Zuletzt gesichert: 14\.03\.2026/))

    const file = new File([JSON.stringify({ format: 'gesundheitsakte.imaging-review', version: 1, study: { studyUid: '2.25.1' } })], 'backup.json', {
      type: 'application/json',
    })
    await act(async () => {
      fireEvent.change(screen.getByTestId('backup-file'), { target: { files: [file] } })
    })
    expect((await screen.findAllByText('Geladen: 3 neu, 1 aktualisiert, 3 unverändert, 0 übersprungen.')).length).toBeGreaterThan(0)
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/imaging/studies/s1/review/import')).toBe(true))

    const wrong = new File(['{"format":"other"}'], 'x.json', { type: 'application/json' })
    await act(async () => {
      fireEvent.change(screen.getByTestId('backup-file'), { target: { files: [wrong] } })
    })
    expect(await screen.findByText('Die Datei ist keine Sicherung einer Durchsicht.')).toBeInTheDocument()
    expect(api.calls.filter((c) => c.path === '/api/v1/imaging/studies/s1/review/import')).toHaveLength(1)
    click.mockRestore()
  })

  it('opens a comment from a search link', async () => {
    install()
    renderApp('/imaging/studies/s1?comment=c2')
    const all = await screen.findByRole('list', { name: 'Alle Kommentare' }, { timeout: 10000 })
    expect(within(all).getByText('Frage zur ganzen Untersuchung').closest('li')).toHaveAttribute('aria-current', 'true')
  })

  it('"Punkt setzen": a click into the image opens the dialog with the point; title and text are saved', async () => {
    const restore = stageSize(400, 400)
    try {
      const api = install()
      await openViewer()
      fireEvent.click(screen.getByRole('button', { name: 'Punkt setzen (M)' }))
      expect(screen.getByRole('button', { name: 'Punkt setzen (M)' })).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getByText('Klick ins Bild setzt einen Punkt, Ziehen einen Bereich.')).toBeInTheDocument()
      const stage = screen.getByRole('application', { name: /Bildfläche/ })
      fireEvent.pointerDown(stage, { button: 0, pointerId: 1, clientX: 115, clientY: 285 })
      fireEvent.pointerUp(stage, { button: 0, pointerId: 1, clientX: 115, clientY: 285 })

      const form = await screen.findByRole('form', { name: 'Neuer Kommentar' })
      expect(within(form).getByText('Punkt bei 25 % / 75 %')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Punkt setzen (M)' })).toHaveAttribute('aria-pressed', 'false')
      fireEvent.change(within(form).getByRole('textbox', { name: /Titel/ }), { target: { value: 'Seitenventrikel' } })
      fireEvent.change(within(form).getByRole('textbox', { name: 'Kommentar' }), { target: { value: 'Heller Bereich' } })
      fireEvent.click(within(form).getByRole('button', { name: 'Kommentar speichern' }))
      await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')).toBe(true))
      expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')!.body).toMatchObject({
        scope: 'slice',
        seriesId: 't2',
        fromIndex: 2,
        sopUid: 'sop-t2-2',
        shape: { kind: 'point', x: 0.25, y: 0.75 },
        title: 'Seitenventrikel',
        text: 'Heller Bereich',
      })
      // the new comment is listed with its title and gets pin 2 next to the existing one
      const here = await screen.findByRole('list', { name: 'Zu diesem Bild' })
      expect(await within(here).findByText('Seitenventrikel')).toBeInTheDocument()
      expect(await screen.findByRole('button', { name: 'Punkt 2' })).toBeInTheDocument()
    } finally {
      restore()
    }
  })

  it('"Bildpunkte" lists comments with points and jumps between slices with points', async () => {
    install()
    await openViewer()
    fireEvent.click(tab(/^Kommentare/))
    const nav = await screen.findByRole('region', { name: 'Bildpunkte' })
    const choose = within(nav).getByRole('combobox', { name: 'Bildpunkt auswählen' })
    expect(within(choose).getByRole('option', { name: /Vergleichsstelle – S 2 · T2 tra · Schicht 3/ })).toBeInTheDocument()
    // on the slice with the point: nothing before or after it
    expect(within(nav).getByRole('button', { name: 'Vorige Schicht mit Punkten' })).toBeDisabled()
    expect(within(nav).getByRole('button', { name: 'Nächste Schicht mit Punkten' })).toBeDisabled()

    fireEvent.keyDown(document.body, { key: 'End' })
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('5 / 5'))
    fireEvent.click(within(nav).getByRole('button', { name: 'Vorige Schicht mit Punkten' }))
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5'))
    // the card shows the pin number and the title as heading
    const here = screen.getByRole('list', { name: 'Zu diesem Bild' })
    const card = within(here).getByText('Vergleichsstelle').closest('li')!
    expect(within(card).getByText('1')).toHaveClass('img-ordinal')
    expect(within(card).getByText('T2 tra · Schicht 3')).toBeInTheDocument()
  })

  it('KI: saves the answer as AI comment and takes over suggested points', async () => {
    const withPoints = {
      ...answer,
      points: [
        { seriesId: 't2', index: 2, sopUid: 'sop-t2-2', frame: 0, x: 0.4, y: 0.3, title: 'Seitenventrikel', text: 'Ein dunkler, länglicher Bereich.', signature: 'sig-p1' },
        { seriesId: 't2', index: 4, sopUid: 'sop-t2-4', frame: 0, x: 0.6, y: 0.5, title: 'Schädelknochen', text: 'Ein heller Rand.', signature: 'sig-p2' },
      ],
    }
    const api = install({ 'POST /api/v1/imaging/ai/ask': () => withPoints })
    await openViewer()
    fireEvent.click(screen.getByRole('button', { name: 'KI fragen' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Strukturen zeigen' }))
    expect(screen.getByRole('checkbox', { name: /Bildpunkte vorschlagen/ })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Vorschau' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Senden' }, { timeout: 10000 }))
    expect(await screen.findByText(answer.text)).toBeInTheDocument()
    expect(api.calls.find((c) => c.path === '/api/v1/imaging/ai/preview')!.body).toMatchObject({ points: true })

    // suggestion on the shown slice: dashed violet pin K1
    expect(screen.getByRole('button', { name: 'KI-Vorschlag K1' })).toBeInTheDocument()
    const list = screen.getByRole('region', { name: 'Bildpunkte der KI' })
    expect(within(list).getByText('Seitenventrikel')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Als KI-Kommentar speichern' }))
    await waitFor(() => expect(api.calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')).toHaveLength(1))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')!.body).toMatchObject({
      scope: 'slice',
      seriesId: 't2',
      fromIndex: 2,
      kind: 'ai',
      aiSignature: 'sig-answer',
      aiModel: 'LM Studio · vision-x',
      text: answer.text,
    })

    fireEvent.click(within(list).getAllByRole('button', { name: 'Übernehmen' })[0]!)
    await waitFor(() => expect(api.calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')).toHaveLength(2))
    expect(api.calls.filter((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/comments')[1]!.body).toMatchObject({
      scope: 'slice',
      seriesId: 't2',
      fromIndex: 2,
      sopUid: 'sop-t2-2',
      shape: { kind: 'point', x: 0.4, y: 0.3 },
      kind: 'ai',
      aiSignature: 'sig-p1',
      title: 'Seitenventrikel',
    })
    await waitFor(() => expect(screen.queryByRole('button', { name: 'KI-Vorschlag K1' })).not.toBeInTheDocument())
    // the saved AI point is a violet pin and a comment marked "KI"
    expect(await screen.findByRole('button', { name: 'Punkt 2' })).toHaveAttribute('data-kind', 'ai')
  })

  it('adds slices to the AI basket and shows the egress preview', async () => {
    const api = install()
    renderApp('/imaging/studies/s1')
    const add = await screen.findByRole('button', { name: 'KI fragen' }, { timeout: 10000 })
    await waitFor(() => expect(add).toBeEnabled())
    fireEvent.click(add)
    // "KI fragen" adds the shown slice and opens the KI tab
    expect(await screen.findByRole('tab', { name: /^KI\s*1$/, selected: true })).toBeInTheDocument()
    const basketList = await screen.findByRole('list', { name: 'KI-Auswahl' })
    expect(within(basketList).getByText('Schicht 3 / 5')).toBeInTheDocument()

    fireEvent.change(screen.getByRole('textbox', { name: 'Deine Frage' }), { target: { value: 'Welche Ebene ist das?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Vorschau' }))
    // shared egress dialog (@/core/ai): always shown for the basket, also for a local provider
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Ausgangsvorschau')).toBeInTheDocument()
    expect(within(dialog).getByText(preview.system)).toBeInTheDocument()
    expect(within(dialog).getByAltText(preview.images[0].label)).toBeInTheDocument()
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/ai/ask')).toBe(false)
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Senden' }, { timeout: 10000 }))

    expect(await screen.findByText(answer.text)).toBeInTheDocument()
    expect(screen.getByText('KI-Antwort – keine Befundung')).toBeInTheDocument()
    const ask = api.calls.find((c) => c.path === '/api/v1/imaging/ai/ask')!
    expect(ask.body).toEqual({ previewId: 'pv1', sha256: preview.sha256 })
    const sent = api.calls.find((c) => c.path === '/api/v1/imaging/ai/preview')!.body as {
      personId: string
      studyId: string
      frames: Array<{ seriesId: string; index: number; center: number; width: number }>
    }
    expect(sent).toMatchObject({ personId: 'p1', studyId: 's1', frames: [{ seriesId: 't2', index: 2, center: 600, width: 1200 }] })
  })

  it('shows the shared local-only error and sends nothing', async () => {
    const localOnly = () =>
      new Response(JSON.stringify({ detail: { code: 'local_only', message: 'blocked', scope: 'global', personName: null } }), {
        status: 403,
        headers: { 'Content-Type': 'application/json' },
      })
    const api = install({ 'POST /api/v1/imaging/ai/preview': localOnly })
    renderApp('/imaging/studies/s1')
    const add = await screen.findByRole('button', { name: 'KI fragen' }, { timeout: 10000 })
    await waitFor(() => expect(add).toBeEnabled())
    fireEvent.click(add)
    fireEvent.change(await screen.findByRole('textbox', { name: 'Deine Frage' }), { target: { value: 'Welche Ebene ist das?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Vorschau' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('„Nur lokal“ ist aktiv')
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/ai/ask')).toBe(false)
  })
})

// --- color series (3D renderings, screenshots): true-color PNG frames, no windowing ----------------
const colorSeries = {
  ...series('vrt', 20, 'VRT farbig', '', 3, 'CT'),
  rows: 3,
  columns: 4,
  pixelSpacing: null,
  windowCenter: null,
  windowWidth: null,
  voiFunction: null,
  windows: [],
  photometric: 'RGB',
  color: true,
}
const colorStudy = { ...study, modalities: ['CT', 'MR'], series: [...study.series, colorSeries] }

function colorFrameResponse(call: FakeCall): Response {
  const index = call.path.split('/')[7]
  return new Response(new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]), {
    status: 200,
    headers: {
      'Content-Type': 'image/png',
      'X-Width': '4',
      'X-Height': '3',
      'X-Spacing-X': '1',
      'X-Spacing-Y': '1',
      'X-Plane': '',
      'X-Left': '',
      'X-Right': '',
      'X-Top': '',
      'X-Bottom': '',
      'X-Color': '1',
      'X-Photometric': 'RGB',
      'X-Index': index,
      'X-Count': '3',
      'X-Instance-Number': String(Number(index) + 1),
      'X-Sop-Uid': `sop-vrt-${index}`,
      'X-Frame': '0',
    },
  })
}

describe('imaging viewer – color series', () => {
  function fakeCanvas() {
    const ctx = {
      drawImage: vi.fn(),
      createImageData: vi.fn((w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4), width: w, height: h })),
      putImageData: vi.fn(),
      setTransform: vi.fn(),
      clearRect: vi.fn(),
      imageSmoothingEnabled: true,
    }
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(ctx as unknown as CanvasRenderingContext2D)
    return ctx
  }

  function installColor() {
    const bitmap = { width: 4, height: 3, close: vi.fn() }
    vi.stubGlobal('createImageBitmap', vi.fn(async () => bitmap))
    const api = install({
      'GET /api/v1/imaging/studies/s1': () => colorStudy,
      'GET /api/v1/imaging/series/*': (call) => {
        if (call.path.endsWith('/image')) return colorFrameResponse(call)
        if (call.path.includes('/frames/')) return frameResponse(call)
        if (call.path.endsWith('/info')) {
          const color = call.path.includes('/vrt/')
          return {
            series: color ? colorSeries : study.series[1],
            index: Number(call.query.get('index')),
            instanceNumber: 1,
            sopUid: 'sop',
            frame: 0,
            tags: [{ tag: '(0028,0004)', keyword: 'PhotometricInterpretation', value: color ? 'RGB' : 'MONOCHROME2' }],
          }
        }
        return new Response('{}', { status: 404 })
      },
      'POST /api/v1/imaging/series/vrt/progress': () => ({
        seriesId: 'vrt', frameCount: 3, viewedCount: 1, status: 'viewed', viewed: [[1, 1]], firstViewedAt: null, lastViewedAt: null,
        completedAt: null,
      }), // prettier-ignore
    })
    return { ...api, bitmap }
  }

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('draws the PNG as it is, hides windowing with a hint; scrolling, zoom, marks and the AI basket keep working', async () => {
    const ctx = fakeCanvas()
    const api = installColor()
    renderApp('/imaging/studies/s1?series=vrt')
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('2 / 3'), { timeout: 10000 })

    // true color: the decoded PNG of the image endpoint is drawn - no float32 request, no windowed RGBA buffer
    await waitFor(() => expect(ctx.drawImage.mock.calls.some((call) => call[0] === api.bitmap)).toBe(true))
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/vrt/frames/1/image')).toBe(true)
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/vrt/frames/1')).toBe(false)
    expect(ctx.putImageData).not.toHaveBeenCalled()

    // no windowing: presets hidden behind a short hint, window tool disabled (also its shortcut F)
    expect(screen.queryByRole('combobox', { name: 'Fenster-Vorgabe' })).not.toBeInTheDocument()
    expect(screen.getByTestId('color-hint')).toHaveTextContent('Farbbild – keine Fensterung')
    const windowTool = screen.getByRole('button', { name: 'Fensterung (F)' })
    expect(windowTool).toBeDisabled()
    fireEvent.keyDown(document.body, { key: 'f' })
    expect(windowTool).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Blättern (B)' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Farbe (RGB)', { selector: '.img-ov-bl div' })).toBeInTheDocument()
    expect(screen.queryByText(/^W .+ L /)).not.toBeInTheDocument()

    // info tab and series list name the kind of pixels
    expect(screen.getByText('Bildart')).toBeInTheDocument()
    expect(screen.getAllByText('Farbe (RGB)').length).toBeGreaterThanOrEqual(2)
    expect(screen.queryByText('Standardfenster')).not.toBeInTheDocument()
    const list = screen.getByRole('list', { name: 'Serien' })
    expect(within(list).getByRole('button', { name: /VRT farbig/ })).toHaveTextContent('Farbe')

    // stack scrolling and zoom
    fireEvent.keyDown(document.body, { key: 'ArrowDown' })
    expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 3')
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/vrt/frames/2/image')).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'Vergrößern' }))
    expect(screen.getByText('Zoom 125 %')).toBeInTheDocument()

    // marks use the frame's SOP UID like grayscale slices
    await waitFor(() => expect(screen.getByRole('button', { name: 'Bild markieren (X)' })).toBeEnabled())
    fireEvent.keyDown(document.body, { key: 'x' })
    await waitFor(() => expect(api.calls.some((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/marks')).toBe(true))
    expect(api.calls.find((c) => c.method === 'POST' && c.path === '/api/v1/imaging/studies/s1/marks')!.body).toEqual({
      seriesId: 'vrt',
      index: 2,
      sopUid: 'sop-vrt-2',
      frame: 0,
    })

    // AI basket: the color slice goes without a window, with a burned-in text hint, through the egress preview
    fireEvent.click(screen.getByRole('button', { name: 'KI fragen' }))
    const basketList = await screen.findByRole('list', { name: 'KI-Auswahl' })
    expect(within(basketList).getByText('Farbbild, ohne Fensterung')).toBeInTheDocument()
    expect(screen.getByText(/eingebrannte Namen oder Daten/)).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Deine Frage' }), { target: { value: 'Was zeigt die Ansicht?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Vorschau' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Ausgangsvorschau')).toBeInTheDocument()
    expect(api.calls.find((c) => c.path === '/api/v1/imaging/ai/preview')!.body).toMatchObject({
      frames: [{ seriesId: 'vrt', index: 2, center: null, width: null }],
    })
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/ai/ask')).toBe(false) // nothing sent before confirming
  })

  it('switching to a grayscale series brings windowing back', async () => {
    fakeCanvas()
    const api = installColor()
    renderApp('/imaging/studies/s1?series=vrt')
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('2 / 3'), { timeout: 10000 })
    expect(screen.queryByRole('combobox', { name: 'Fenster-Vorgabe' })).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Serie wählen' }), { target: { value: 't2' } })
    await waitFor(() => expect(screen.getByTestId('slice-number')).toHaveTextContent('3 / 5'))
    expect(await screen.findByRole('combobox', { name: 'Fenster-Vorgabe' })).toBeInTheDocument()
    expect(screen.queryByTestId('color-hint')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Fensterung (F)' })).toBeEnabled()
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/t2/frames/2')).toBe(true))
    expect(api.calls.some((c) => c.path === '/api/v1/imaging/series/t2/frames/2/image')).toBe(false)
    await waitFor(() => expect(screen.getByText(/^W .+ L /, { selector: '.img-ov-bl div' })).toBeInTheDocument())
  })
})
