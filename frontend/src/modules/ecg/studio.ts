/** API of the ECG studio: traces, reconstruction, smartwatch import, analysis, comments and the AI selection. */
import { api, apiFetch, ApiError, unwrap, type Schemas } from '@/core/api'
import type { EcgExam } from './api'

export type Trace = Schemas['EcgTraceRead']
export type TraceData = Schemas['EcgTraceData']
export type TraceSource = Trace['source']
export type Analysis = Schemas['EcgAnalysisRead']
export type LeadAnalysis = Schemas['EcgLeadAnalysis']
export type AnalysisSummary = Schemas['EcgAnalysisSummary']
export type Reconstruction = Schemas['EcgReconstructionResult']
export type DigitizeBody = Schemas['EcgDigitizeRequest']
export type VectorBody = Schemas['EcgVectorRequest']
export type SourceDoc = Schemas['EcgSourceDocument']
export type Comment = Schemas['EcgCommentRead']
export type CommentCreate = Schemas['EcgCommentCreate']
export type CommentUpdate = Schemas['EcgCommentUpdate']
export type CommentLevel = Comment['level']
export type CommentTarget = Comment['target']
export type Rect = Schemas['EcgRect']
export type Shape = NonNullable<Comment['shape']>
export type AiItem = Schemas['EcgAiItem']
export type AiAnswer = Schemas['EcgAiAnswer']
export type AiPreviewBody = Schemas['EcgAiPreviewRequest']

export const COMMENT_LEVELS: CommentLevel[] = ['info', 'interesting', 'flagged', 'question']
export const MAX_BASKET = 6
export const MAX_WINDOW_MS = 12000

export const studioKeys = {
  traces: (examId: string) => ['ecg', 'traces', examId] as const,
  data: (traceId: string) => ['ecg', 'trace-data', traceId] as const,
  analysis: (traceId: string) => ['ecg', 'analysis', traceId] as const,
  sources: (examId: string) => ['ecg', 'sources', examId] as const,
  comments: (examId: string) => ['ecg', 'comments', examId] as const,
  tags: (personId: string) => ['ecg', 'comment-tags', personId] as const,
}

const exam = (examId: string) => ({ params: { path: { exam_id: examId } } })
const trace = (traceId: string) => ({ params: { path: { trace_id: traceId } } })

export const listTraces = (examId: string) => unwrap(api.GET('/api/v1/ecg/{exam_id}/traces', exam(examId)))
export const getTraceData = (traceId: string) => unwrap(api.GET('/api/v1/ecg/traces/{trace_id}/data', trace(traceId)))
export const getAnalysis = (traceId: string) => unwrap(api.GET('/api/v1/ecg/traces/{trace_id}/analysis', trace(traceId)))
export const updateTrace = (traceId: string, body: Schemas['EcgTraceUpdate']) =>
  unwrap(api.PATCH('/api/v1/ecg/traces/{trace_id}', { ...trace(traceId), body }))
export async function deleteTrace(traceId: string) {
  const { response, error } = await api.DELETE('/api/v1/ecg/traces/{trace_id}', trace(traceId))
  if (!response.ok) throw ApiError.from(response.status, error)
}
export const listSources = (examId: string) => unwrap(api.GET('/api/v1/ecg/{exam_id}/sources', exam(examId)))
export const digitize = (examId: string, body: DigitizeBody) =>
  unwrap(api.POST('/api/v1/ecg/{exam_id}/traces/digitize', { ...exam(examId), body }))
export const readVector = (examId: string, body: VectorBody) =>
  unwrap(api.POST('/api/v1/ecg/{exam_id}/traces/vector', { ...exam(examId), body }))

export async function importSmartwatch(examId: string, file: File): Promise<Trace> {
  const form = new FormData()
  form.append('file', file, file.name)
  const response = await apiFetch(`/api/v1/ecg/${examId}/traces/smartwatch`, { method: 'POST', body: form })
  return response.json() as Promise<Trace>
}

export async function importSmartwatchExam(personId: string, file: File): Promise<EcgExam> {
  const form = new FormData()
  form.append('person_id', personId)
  form.append('file', file, file.name)
  const response = await apiFetch('/api/v1/ecg/import/smartwatch', { method: 'POST', body: form })
  return response.json() as Promise<EcgExam>
}

export const listComments = (examId: string) => unwrap(api.GET('/api/v1/ecg/{exam_id}/comments', exam(examId)))
export const createComment = (examId: string, body: CommentCreate) =>
  unwrap(api.POST('/api/v1/ecg/{exam_id}/comments', { ...exam(examId), body }))
export const updateComment = (commentId: string, body: CommentUpdate) =>
  unwrap(api.PATCH('/api/v1/ecg/comments/{comment_id}', { params: { path: { comment_id: commentId } }, body }))
export async function deleteComment(commentId: string) {
  const { response, error } = await api.DELETE('/api/v1/ecg/comments/{comment_id}', { params: { path: { comment_id: commentId } } })
  if (!response.ok) throw ApiError.from(response.status, error)
}
export const listTags = (personId: string) => unwrap(api.GET('/api/v1/ecg/comments/tags', { params: { query: { person_id: personId } } }))
export const aiPreview = (body: AiPreviewBody) => unwrap(api.POST('/api/v1/ecg/ai/preview', { body }))
export const aiAsk = (preview: { id: string; sha256: string }) =>
  unwrap(api.POST('/api/v1/ecg/ai/ask', { body: { previewId: preview.id, sha256: preview.sha256 } }))

// --- images ------------------------------------------------------------------------------------------
export const pageImageUrl = (documentId: string, pageNo: number, dpi = 110) => `/api/v1/documents/${documentId}/pages/${pageNo}/image?dpi=${dpi}`
export const cropUrl = (examId: string, documentId: string, pageNo: number, rect: Rect, maxSide = 480) => {
  const q = new URLSearchParams({ x: rect.x.toFixed(4), y: rect.y.toFixed(4), w: rect.w.toFixed(4), h: rect.h.toFixed(4), max_side: String(maxSide) })
  return `/api/v1/ecg/${examId}/sources/${documentId}/pages/${pageNo}/crop?${q}`
}
export const traceOriginalUrl = (traceId: string) => `/api/v1/ecg/traces/${traceId}/original?max_side=4000`
export const tracePlotUrl = (traceId: string, lead: string | null, fromMs: number, toMs: number, maxSide = 480) => {
  const q = new URLSearchParams({ from_ms: String(Math.round(fromMs)), to_ms: String(Math.round(toMs)), max_side: String(maxSide) })
  if (lead) q.set('lead', lead)
  return `/api/v1/ecg/traces/${traceId}/plot?${q}`
}

/** Pixel size of the reconstruction region (for the side-by-side view); null if unknown. */
export function cropMm(trace: Trace): { width: number; height: number } | null {
  const params = trace.params as { cropPx?: [number, number]; grid?: { pxPerMmX?: number; pxPerMmY?: number } }
  const px = params.cropPx
  const grid = params.grid
  if (!px || !grid?.pxPerMmX || !grid.pxPerMmY) return null
  return { width: px[0] / grid.pxPerMmX, height: px[1] / grid.pxPerMmY }
}
