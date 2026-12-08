/** Synthetic fixtures for the capture tests (no real data). */
import { demoPerson } from '@/test/fakeApi'

export const NOW = '2026-12-03T10:00:00Z'

export const testSchema = {
  kind: 'test.entries',
  module: 'test',
  documentKinds: ['other'],
  schemaVersion: 1,
  label: { de: 'Testeinträge', en: 'Test entries' },
  jsonSchema: {
    type: 'object',
    title: 'Payload',
    properties: { items: { type: 'array', title: 'Einträge', items: { $ref: '#/$defs/Item' } } },
    $defs: {
      Item: {
        type: 'object',
        properties: {
          title: { type: 'string', title: 'Titel' },
          entry_date: { type: 'string', format: 'date', title: 'Datum' },
          value: { anyOf: [{ type: 'number' }, { type: 'null' }], default: null, title: 'Wert' },
        },
        required: ['title', 'entry_date'],
      },
    },
  },
}

export function makeCapture(overrides: Record<string, unknown> = {}) {
  return {
    id: 'c1',
    personId: demoPerson.id,
    documentId: 'd1',
    module: 'test',
    kind: 'test.entries',
    schemaVersion: 1,
    payload: { items: [{ title: 'Kontrolltermin', entry_date: '2026-03-12', value: 1.5 }] },
    checks: [
      { item: '/items/0/title', rule: 'value_in_text', status: 'ok', message: 'Steht wörtlich im Text (S. 1).', pageNo: 1, bbox: [0.1, 0.2, 0.3, 0.22] },
      { item: '/items/0/value', rule: 'value_in_text', status: 'warn', message: '„1.5“ steht nicht wörtlich im Text.', pageNo: null, bbox: null },
    ],
    status: 'review',
    method: 'llm',
    model: 'local-model',
    error: null,
    appliedRefs: null,
    appliedAt: null,
    createdAt: NOW,
    updatedAt: NOW,
    confirmed: [],
    strategy: 'text',
    jobId: 'j1',
    hasExtraction: true,
    ...overrides,
  }
}

export const testDocument = {
  id: 'd1',
  personId: demoPerson.id,
  kind: 'other',
  title: 'Synthetischer Befund',
  documentDate: '2026-03-12',
  providerId: null,
  fileUrl: '/api/v1/documents/d1/file',
  originalFilename: 'befund.pdf',
  sha256: 'x'.repeat(64),
  mime: 'application/pdf',
  sizeBytes: 1000,
  pageCount: 1,
  textSource: 'text_layer',
  status: 'ready',
  error: null,
  uploadedBy: null,
  createdAt: NOW,
  updatedAt: NOW,
}

export const testDocumentDetail = {
  ...testDocument,
  pages: [{ pageNo: 1, width: 595, height: 842, textSource: 'text_layer', hasText: true, imageUrl: '/api/v1/documents/d1/pages/1/image' }],
}

export const testDocumentText = {
  documentId: 'd1',
  textSource: 'text_layer',
  pageCount: 1,
  pages: [
    {
      pageNo: 1,
      text: 'Kontrolltermin am 12.03.2026',
      width: 595,
      height: 842,
      words: [
        { text: 'Kontrolltermin', x0: 0.1, y0: 0.2, x1: 0.3, y1: 0.22 },
        { text: 'am', x0: 0.31, y0: 0.2, x1: 0.34, y1: 0.22 },
        { text: '12.03.2026', x0: 0.35, y0: 0.2, x1: 0.45, y1: 0.22 },
      ],
    },
  ],
}

export const testPreview = {
  id: 'pv1',
  sha256: 'a'.repeat(64),
  expiresAt: '2026-12-03T10:10:00Z',
  purpose: 'capture.extract',
  personId: demoPerson.id,
  provider: { id: 'prov1', name: 'Cloud Test', kind: 'anthropic', model: 'claude-sonnet-5-5', isLocal: false, host: 'api.anthropic.com' },
  method: 'POST',
  url: 'https://api.anthropic.com/v1/messages',
  task: 'extract',
  bytes: 2048,
  system: 'Du liest ein medizinisches Dokument …',
  messages: [{ role: 'user', text: 'Dokument: Kontrolltermin am 12.03.2026' }],
  images: [],
  schema: null,
  payloadText: '{"model":"claude-sonnet-5-5"}',
  requiresConfirmation: true,
}

export function jsonError(status: number, code: string): Response {
  return new Response(JSON.stringify({ detail: { code, message: code } }), { status, headers: { 'Content-Type': 'application/json' } })
}
