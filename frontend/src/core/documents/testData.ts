/** Synthetic fixtures for the documents/links tests (never real data). */
export function fakeDocument(overrides: Record<string, unknown> = {}) {
  return {
    id: 'd1',
    personId: 'p1',
    kind: 'lab_report',
    kindAuto: false,
    title: 'Synthetischer Laborbefund',
    documentDate: '2026-03-12',
    providerId: null,
    originalFilename: 'befund.pdf',
    sha256: 'a'.repeat(64),
    mime: 'application/pdf',
    sizeBytes: 2048,
    pageCount: 2,
    textSource: 'text_layer',
    status: 'ready',
    error: null,
    createdAt: '2026-03-12T10:00:00Z',
    updatedAt: '2026-03-12T10:00:00Z',
    fileUrl: '/api/v1/documents/d1/file',
    ...overrides,
  }
}
