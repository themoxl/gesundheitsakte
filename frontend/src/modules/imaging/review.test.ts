import type { TFunction } from 'i18next'
import { describe, expect, it } from 'vitest'
import type { Comment, Frame, Progress, StudyDetail } from './api'
import { applyTemplate } from './ChecklistTab'
import { reviewScope } from './ProgressTab'
import { commentApplies, markersFor, mergeRanges, parseTemplateFile, rangeCount, safeFileName, templateFile, withSeriesProgress } from './review'
import { regionFrom } from './ViewerStage'

const comment = (patch: Partial<Comment>): Comment => ({
  id: 'c',
  studyId: 's1',
  personId: 'p1',
  seriesId: 't2',
  seriesLabel: 'T2 tra',
  scope: 'slice',
  fromIndex: 2,
  toIndex: 2,
  sopUid: null,
  frame: null,
  shape: null,
  level: 'info',
  tags: [],
  text: 'Synthetisch',
  title: null,
  kind: 'user',
  aiModel: null,
  createdBy: null,
  createdAt: '2026-03-13T10:00:00Z',
  updatedAt: '2026-03-13T10:00:00Z',
  ...patch,
})

const frame = {
  seriesId: 't2', pixels: new Float32Array(1), color: false, image: null, photometric: '', cols: 1, rows: 1, spacingX: 1, spacingY: 1, defaultCenter: 0, defaultWidth: 1,
  voi: 'LINEAR' as const, inverted: false, plane: 'axial', left: '', right: '', top: '', bottom: '',
  instanceNumber: 7, sopUid: '1.2.3', frame: 0, index: 6, count: 10,
} satisfies Frame // prettier-ignore

describe('comments', () => {
  it('apply to the shown slice by scope', () => {
    expect(commentApplies(comment({ scope: 'slice', fromIndex: 2, toIndex: 2 }), 't2', 2)).toBe(true)
    expect(commentApplies(comment({ scope: 'slice', fromIndex: 2, toIndex: 2 }), 't2', 3)).toBe(false)
    expect(commentApplies(comment({ scope: 'range', fromIndex: 2, toIndex: 5 }), 't2', 5)).toBe(true)
    expect(commentApplies(comment({ scope: 'range', fromIndex: 2, toIndex: 5 }), 'other', 3)).toBe(false)
    expect(commentApplies(comment({ scope: 'series', fromIndex: null, toIndex: null }), 't2', 99)).toBe(true)
    expect(commentApplies(comment({ scope: 'study', seriesId: null }), 'other', 0)).toBe(true)
  })

  it('draw points and regions on the frame they were set on (SOP UID first, else the stack position)', () => {
    const markers = markersFor(
      [
        comment({ id: 'a', sopUid: '1.2.3', frame: 0, fromIndex: 1, shape: { kind: 'point', x: 0.2, y: 0.3, w: null, h: null } }),
        comment({ id: 'b', sopUid: '9.9', frame: 0, fromIndex: 6, shape: { kind: 'point', x: 0.2, y: 0.3, w: null, h: null } }),
        comment({ id: 'c', fromIndex: 6, shape: { kind: 'rect', x: 0.1, y: 0.1, w: 0.4, h: 0.2 } }),
        comment({ id: 'd', fromIndex: 6, shape: null }),
        comment({ id: 'e', seriesId: 'other', fromIndex: 6, shape: { kind: 'point', x: 0.5, y: 0.5, w: null, h: null } }),
      ],
      frame,
    )
    expect(markers.map((m) => [m.id, m.number, m.w ?? null])).toEqual([
      ['a', 1, null],
      ['c', 2, 0.4],
    ])
    expect(markersFor([], null)).toEqual([])
  })

  it('normalises dragged regions in any direction and clamps them to the image', () => {
    expect(regionFrom({ x: 0.8, y: 0.9 }, { x: 0.2, y: 0.5 })).toEqual({ kind: 'rect', x: 0.2, y: 0.5, w: 0.6, h: 0.4 })
    expect(regionFrom({ x: -0.5, y: 0.5 }, { x: 0.25, y: 1.4 })).toEqual({ kind: 'rect', x: 0, y: 0.5, w: 0.25, h: 0.5 })
  })
})

describe('progress', () => {
  it('merges ranges and recomputes totals after one series changed', () => {
    expect(mergeRanges([[5, 3], [0, 1], [2, 2], [8, 9]])).toEqual([[0, 5], [8, 9]]) // prettier-ignore
    expect(rangeCount([[0, 5], [8, 9]])).toBe(8) // prettier-ignore
    const base: Progress = {
      studyId: 's1',
      series: [
        { seriesId: 'a', frameCount: 3, viewedCount: 0, status: 'unseen', viewed: [], firstViewedAt: null, lastViewedAt: null, completedAt: null },
        { seriesId: 'b', frameCount: 2, viewedCount: 1, status: 'viewed', viewed: [[0, 0]], firstViewedAt: null, lastViewedAt: null, completedAt: null },
      ],
      seriesTotal: 2,
      seriesViewed: 1,
      seriesComplete: 0,
      framesTotal: 5,
      framesViewed: 1,
    }
    const next = withSeriesProgress(base, { ...base.series[0], viewedCount: 3, status: 'complete', viewed: [[0, 2]] })
    expect([next.seriesViewed, next.seriesComplete, next.framesViewed]).toEqual([2, 1, 4])
  })

  it('describes the scope of the review in plain words', () => {
    const t = ((key: string, values?: Record<string, unknown>) => `${key}${values ? JSON.stringify(values) : ''}`) as unknown as TFunction
    const study = { series: [{ id: 'a', seriesNumber: 1, label: 'T2' }, { id: 'b', seriesNumber: 2, label: 'T1' }] } as unknown as StudyDetail
    const progress = {
      series: [
        { seriesId: 'a', status: 'complete', viewedCount: 3, frameCount: 3 },
        { seriesId: 'b', status: 'unseen', viewedCount: 0, frameCount: 4 },
      ],
      framesViewed: 3,
      framesTotal: 7,
      seriesViewed: 1,
      seriesTotal: 2,
    } as unknown as Progress
    const lines = reviewScope(study, progress, undefined, t)
    expect(lines[0]).toContain('progress.scope.frames')
    expect(lines.some((l) => l.startsWith('progress.scope.complete'))).toBe(true)
    expect(lines.some((l) => l.startsWith('progress.scope.unseen'))).toBe(true)
    expect(lines.some((l) => l.startsWith('progress.scope.partial'))).toBe(false)
  })
})

describe('checklist templates', () => {
  it('apply as list (keeping ids of equal questions) or append only the missing ones', () => {
    const current = [
      { id: 'q1', question: 'Erste Frage', hint: '' },
      { id: 'q2', question: 'Zweite Frage', hint: '' },
    ]
    const template = [
      { question: 'zweite frage ', hint: 'H' },
      { question: 'Neue Frage', hint: '' },
    ]
    expect(applyTemplate(current, template, 'replace')).toEqual([
      { id: 'q2', question: 'zweite frage ', hint: 'H' },
      { id: null, question: 'Neue Frage', hint: '' },
    ])
    expect(applyTemplate(current, template, 'append').map((q) => q.question)).toEqual(['Erste Frage', 'Zweite Frage', 'Neue Frage'])
  })

  it('round-trips the own file format and reads lenient lists', () => {
    const file = templateFile('Meine Liste', [{ id: 'x', question: 'Frage A', hint: 'Hinweis' }])
    expect(file).toEqual({ format: 'gesundheitsakte.imaging-checklist', version: 1, name: 'Meine Liste', questions: [{ question: 'Frage A', hint: 'Hinweis' }] })
    expect(parseTemplateFile(JSON.stringify(file))).toEqual({ name: 'Meine Liste', questions: [{ question: 'Frage A', hint: 'Hinweis' }] })
    expect(parseTemplateFile(JSON.stringify({ questions: [{ title: 'Titel' }, 'Nur Text', { nothing: 1 }] }))).toEqual({
      name: '',
      questions: [
        { question: 'Titel', hint: '' },
        { question: 'Nur Text', hint: '' },
      ],
    })
    expect(parseTemplateFile('kein json')).toBeNull()
    expect(parseTemplateFile('{"questions": []}')).toBeNull()
  })

  it('makes safe file names', () => {
    expect(safeFileName('MRT Schädel (synthetisch)')).toBe('mrt-schadel-synthetisch')
    expect(safeFileName('***')).toBe('untersuchung')
  })
})
