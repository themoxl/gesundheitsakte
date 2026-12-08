/**
 * Data access of the imaging module: typed calls (generated client) + the frame endpoints: binary float32 for
 * grayscale series (windowed in the browser), PNG for color series (true color, converted on the server).
 * Query keys start with 'imaging'; mutations on person data also invalidate ['thea'] (thea.md §8).
 */
import type { TFunction } from 'i18next'
import { api, apiFetch, ApiError, errorMessage, unwrap, type Schemas } from '@/core/api'
import { normalizeVoi, type VoiFunction } from './windowing'

export type Study = Schemas['StudyRead']
export type StudyDetail = Schemas['StudyDetail']
export type Series = Schemas['ImagingSeriesRead']
export type SeriesInfo = Schemas['SeriesInfo']
export type StudyLink = Schemas['StudyLinkRead']
export type AiAnswer = Schemas['ImagingAiAnswer']
export type AiFrameRef = Schemas['ImagingAiFrameRef']
export type AiPoint = Schemas['ImagingAiPoint']
export type Job = Schemas['JobRead']
export type Mark = Schemas['ImagingMarkRead']
export type Comment = Schemas['ImagingCommentRead']
export type CommentCreate = Schemas['ImagingCommentCreate']
export type CommentUpdate = Schemas['ImagingCommentUpdate']
export type CommentScope = Comment['scope']
export type CommentLevel = Comment['level']
export type Shape = Schemas['ImagingShape-Input']
export type ChecklistItem = Schemas['ImagingChecklistItemRead']
export type ChecklistAnswer = ChecklistItem['answer']
export type ChecklistQuestion = Schemas['ImagingChecklistQuestion-Input']
export type ChecklistTemplate = Schemas['ImagingChecklistTemplateRead']
export type Progress = Schemas['ImagingProgressRead']
export type SeriesProgress = Schemas['ImagingSeriesProgressRead']
export type SeriesStatus = SeriesProgress['status']
export type Review = Schemas['ImagingReviewRead']
export type ReviewBackup = Schemas['ImagingReviewExport-Input']
export type ReviewImportResult = Schemas['ImagingReviewImportResult']
export type TagCount = Schemas['ImagingTagCount']

export const COMMENT_SCOPES: CommentScope[] = ['slice', 'range', 'series', 'study']
export const COMMENT_LEVELS: CommentLevel[] = ['info', 'interesting', 'flagged', 'question']
export const CHECKLIST_ANSWERS: ChecklistAnswer[] = ['open', 'yes', 'no', 'unclear']
export const REVIEW_FORMAT = 'gesundheitsakte.imaging-review'

export const API = '/api/v1/imaging'

export const imagingKeys = {
  all: ['imaging'] as const,
  studies: (personId: string) => ['imaging', 'studies', personId] as const,
  study: (studyId: string) => ['imaging', 'study', studyId] as const,
  info: (seriesId: string, index: number) => ['imaging', 'info', seriesId, index] as const,
  links: (studyId: string) => ['imaging', 'links', studyId] as const,
  job: (jobId: string) => ['imaging', 'job', jobId] as const,
  documents: (personId: string) => ['imaging', 'documents', personId] as const,
  documentText: (documentId: string) => ['imaging', 'document-text', documentId] as const,
  marks: (studyId: string) => ['imaging', 'marks', studyId] as const,
  comments: (studyId: string) => ['imaging', 'comments', studyId] as const,
  tags: (personId: string) => ['imaging', 'comment-tags', personId] as const,
  checklist: (studyId: string) => ['imaging', 'checklist', studyId] as const,
  templates: (personId: string) => ['imaging', 'checklist-templates', personId] as const,
  progress: (studyId: string) => ['imaging', 'progress', studyId] as const,
  review: (studyId: string) => ['imaging', 'review', studyId] as const,
}

export const listStudies = (personId: string) =>
  unwrap(api.GET('/api/v1/imaging/studies', { params: { query: { person_id: personId, limit: 500 } } }))

export const getStudy = (studyId: string) =>
  unwrap(api.GET('/api/v1/imaging/studies/{study_id}', { params: { path: { study_id: studyId } } }))

export const updateStudy = (studyId: string, title: string | null) =>
  unwrap(api.PATCH('/api/v1/imaging/studies/{study_id}', { params: { path: { study_id: studyId } }, body: { title } }))

export const deleteStudy = (studyId: string) =>
  unwrap(api.DELETE('/api/v1/imaging/studies/{study_id}', { params: { path: { study_id: studyId } } }))

export const getSeriesInfo = (seriesId: string, index: number) =>
  unwrap(api.GET('/api/v1/imaging/series/{series_id}/info', { params: { path: { series_id: seriesId }, query: { index } } }))

export const listStudyLinks = (studyId: string) =>
  unwrap(api.GET('/api/v1/imaging/studies/{study_id}/links', { params: { path: { study_id: studyId } } }))

export const linkReport = (studyId: string, documentId: string) =>
  unwrap(
    api.POST('/api/v1/imaging/studies/{study_id}/links', {
      params: { path: { study_id: studyId } },
      body: { toType: 'document', toId: documentId, relation: 'report' },
    }),
  )

export const unlink = (linkId: string) => unwrap(api.DELETE('/api/v1/links/{link_id}', { params: { path: { link_id: linkId } } }))

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 200 } } }))

export const getDocumentText = (documentId: string) =>
  unwrap(api.GET('/api/v1/documents/{document_id}/text', { params: { path: { document_id: documentId } } }))

export const getJob = (jobId: string) => unwrap(api.GET('/api/v1/jobs/{job_id}', { params: { path: { job_id: jobId } } }))

/** Shared egress preview (`ai_egress`, purpose `imaging.slices`): the server renders the slices and stores the package. */
export const aiPreview = (body: Schemas['ImagingAiPreviewRequest']) => unwrap(api.POST('/api/v1/imaging/ai/preview', { body }))

/** Send exactly the confirmed preview (hash-checked, one-shot); the answer passes the server-side guard. */
export const aiAsk = (preview: { id: string; sha256: string }) =>
  unwrap(api.POST('/api/v1/imaging/ai/ask', { body: { previewId: preview.id, sha256: preview.sha256 } }))

// --- review data -----------------------------------------------------------------------------------
const study = (studyId: string) => ({ params: { path: { study_id: studyId } } })

export const getReview = (studyId: string) => unwrap(api.GET('/api/v1/imaging/studies/{study_id}/review', study(studyId)))
export const putSummary = (studyId: string, summary: string) =>
  unwrap(api.PUT('/api/v1/imaging/studies/{study_id}/review/summary', { ...study(studyId), body: { summary } }))
export const exportReview = (studyId: string) => unwrap(api.POST('/api/v1/imaging/studies/{study_id}/review/export', study(studyId)))
export const importReview = (studyId: string, body: ReviewBackup) =>
  unwrap(api.POST('/api/v1/imaging/studies/{study_id}/review/import', { ...study(studyId), body }))

export const listMarks = (studyId: string) => unwrap(api.GET('/api/v1/imaging/studies/{study_id}/marks', study(studyId)))
export const createMark = (studyId: string, body: Schemas['ImagingMarkCreate']) =>
  unwrap(api.POST('/api/v1/imaging/studies/{study_id}/marks', { ...study(studyId), body }))
export const deleteMark = (markId: string) => unwrap(api.DELETE('/api/v1/imaging/marks/{mark_id}', { params: { path: { mark_id: markId } } }))

export const listComments = (studyId: string) => unwrap(api.GET('/api/v1/imaging/studies/{study_id}/comments', study(studyId)))
export const createComment = (studyId: string, body: CommentCreate) =>
  unwrap(api.POST('/api/v1/imaging/studies/{study_id}/comments', { ...study(studyId), body }))
export const updateComment = (commentId: string, body: CommentUpdate) =>
  unwrap(api.PATCH('/api/v1/imaging/comments/{comment_id}', { params: { path: { comment_id: commentId } }, body }))
export const deleteComment = (commentId: string) =>
  unwrap(api.DELETE('/api/v1/imaging/comments/{comment_id}', { params: { path: { comment_id: commentId } } }))
export const listCommentTags = (personId: string) =>
  unwrap(api.GET('/api/v1/imaging/comment-tags', { params: { query: { person_id: personId } } }))

export const getChecklist = (studyId: string) => unwrap(api.GET('/api/v1/imaging/studies/{study_id}/checklist', study(studyId)))
export const putChecklist = (studyId: string, items: ChecklistQuestion[]) =>
  unwrap(api.PUT('/api/v1/imaging/studies/{study_id}/checklist', { ...study(studyId), body: { items } }))
export const answerChecklistItem = (itemId: string, body: Schemas['ImagingChecklistItemUpdate']) =>
  unwrap(api.PATCH('/api/v1/imaging/checklist-items/{item_id}', { params: { path: { item_id: itemId } }, body }))
export const listTemplates = (personId: string) =>
  unwrap(api.GET('/api/v1/imaging/checklist-templates', { params: { query: { person_id: personId } } }))
export const createTemplate = (body: Schemas['ImagingChecklistTemplateCreate']) => unwrap(api.POST('/api/v1/imaging/checklist-templates', { body }))
export const deleteTemplate = (templateId: string) =>
  unwrap(api.DELETE('/api/v1/imaging/checklist-templates/{template_id}', { params: { path: { template_id: templateId } } }))

export const getProgress = (studyId: string) => unwrap(api.GET('/api/v1/imaging/studies/{study_id}/progress', study(studyId)))
export const recordProgress = (seriesId: string, indices: number[]) =>
  unwrap(api.POST('/api/v1/imaging/series/{series_id}/progress', { params: { path: { series_id: seriesId } }, body: { indices } }))
export const resetProgress = (studyId: string) => unwrap(api.DELETE('/api/v1/imaging/studies/{study_id}/progress', study(studyId)))

export const previewUrl = (seriesId: string, index: number, window?: { center: number; width: number } | null, maxSide = 160) => {
  const query = new URLSearchParams({ max_side: String(maxSide) })
  if (window) {
    query.set('center', String(window.center))
    query.set('width', String(window.width))
  }
  return `${API}/series/${encodeURIComponent(seriesId)}/frames/${index}/preview?${query.toString()}`
}

/** One frame at its native matrix as PNG (true color for color series). */
export const frameImageUrl = (seriesId: string, index: number) => `${API}/series/${encodeURIComponent(seriesId)}/frames/${index}/image`

// --- frames ----------------------------------------------------------------------------------------
export interface Frame {
  seriesId: string
  /** float32 values after the modality LUT (grayscale); empty for color frames */
  pixels: Float32Array
  /** true-color frame: `image` is drawn as it is, never windowed */
  color: boolean
  /** decoded PNG of a color frame (ImageBitmap, else an <img>); null for grayscale */
  image: CanvasImageSource | null
  /** photometric interpretation of the stored object (RGB, YBR_FULL_422, PALETTE COLOR ...); '' for grayscale */
  photometric: string
  cols: number
  rows: number
  spacingX: number
  spacingY: number
  defaultCenter: number
  defaultWidth: number
  voi: VoiFunction
  inverted: boolean
  plane: string
  left: string
  right: string
  top: string
  bottom: string
  instanceNumber: number | null
  sopUid: string
  frame: number
  index: number
  count: number
}

const NO_PIXELS = new Float32Array(0)

const FRAME_CACHE = new Map<string, Frame>()
const FRAME_CACHE_SIZE = 24

function cacheFrame(key: string, frame: Frame) {
  FRAME_CACHE.delete(key)
  FRAME_CACHE.set(key, frame)
  while (FRAME_CACHE.size > FRAME_CACHE_SIZE) {
    const oldest = FRAME_CACHE.keys().next().value
    if (oldest === undefined) break
    FRAME_CACHE.delete(oldest)
  }
}

export function clearFrameCache() {
  FRAME_CACHE.clear()
}

const num = (value: string | null, fallback: number) => {
  const parsed = value === null || value === '' ? NaN : Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

/** Parse the binary frame response (float32 LE, row-major) and its X-* headers. */
export async function parseFrame(seriesId: string, response: Response): Promise<Frame> {
  const h = response.headers
  const buffer = await response.arrayBuffer()
  const cols = num(h.get('X-Width'), 0)
  const rows = num(h.get('X-Height'), 0)
  if (!(cols > 0 && rows > 0) || buffer.byteLength !== cols * rows * 4) {
    throw new ApiError(422, 'frame_incomplete', 'Incomplete frame data')
  }
  const instance = h.get('X-Instance-Number')
  return {
    seriesId,
    pixels: new Float32Array(buffer),
    color: false,
    image: null,
    photometric: '',
    cols,
    rows,
    spacingX: num(h.get('X-Spacing-X'), 1) || 1,
    spacingY: num(h.get('X-Spacing-Y'), 1) || 1,
    defaultCenter: num(h.get('X-Center'), 0),
    defaultWidth: num(h.get('X-Window'), 1),
    voi: normalizeVoi(h.get('X-VOI')),
    inverted: h.get('X-Inverted') === '1',
    plane: h.get('X-Plane') ?? '',
    left: h.get('X-Left') ?? '',
    right: h.get('X-Right') ?? '',
    top: h.get('X-Top') ?? '',
    bottom: h.get('X-Bottom') ?? '',
    instanceNumber: instance === null || instance === '' ? null : num(instance, 0),
    sopUid: h.get('X-Sop-Uid') ?? '',
    frame: num(h.get('X-Frame'), 0),
    index: num(h.get('X-Index'), 0),
    count: num(h.get('X-Count'), 0),
  }
}

/** PNG/WebP -> something a canvas can draw: an ImageBitmap where available, else a decoded <img>. */
export async function decodeImage(blob: Blob): Promise<CanvasImageSource> {
  try {
    if (typeof createImageBitmap === 'function') return await createImageBitmap(blob)
    const url = URL.createObjectURL(blob)
    try {
      const img = new Image()
      img.src = url
      await img.decode()
      return img
    } finally {
      URL.revokeObjectURL(url)
    }
  } catch {
    throw new ApiError(422, 'frame_decode_failed', 'The frame image could not be decoded')
  }
}

/** Parse the image frame response (PNG of a color frame) and its X-* headers. No window: drawn as it is. */
export async function parseImageFrame(seriesId: string, response: Response): Promise<Frame> {
  const h = response.headers
  const cols = num(h.get('X-Width'), 0)
  const rows = num(h.get('X-Height'), 0)
  if (!(cols > 0 && rows > 0)) throw new ApiError(422, 'frame_incomplete', 'Incomplete frame data')
  const image = await decodeImage(await response.blob())
  const instance = h.get('X-Instance-Number')
  return {
    seriesId,
    pixels: NO_PIXELS,
    color: true,
    image,
    photometric: h.get('X-Photometric') || (h.get('X-Color') === '1' ? 'RGB' : 'MONOCHROME2'),
    cols,
    rows,
    spacingX: num(h.get('X-Spacing-X'), 1) || 1,
    spacingY: num(h.get('X-Spacing-Y'), 1) || 1,
    defaultCenter: 127.5,
    defaultWidth: 256,
    voi: 'LINEAR',
    inverted: false,
    plane: h.get('X-Plane') ?? '',
    left: h.get('X-Left') ?? '',
    right: h.get('X-Right') ?? '',
    top: h.get('X-Top') ?? '',
    bottom: h.get('X-Bottom') ?? '',
    instanceNumber: instance === null || instance === '' ? null : num(instance, 0),
    sopUid: h.get('X-Sop-Uid') ?? '',
    frame: num(h.get('X-Frame'), 0),
    index: num(h.get('X-Index'), 0),
    count: num(h.get('X-Count'), 0),
  }
}

/** One frame: float32 values for grayscale series, the true-color PNG for color series (`color`). */
export async function fetchFrame(seriesId: string, index: number, signal?: AbortSignal, color = false): Promise<Frame> {
  const key = `${seriesId}:${index}${color ? ':image' : ''}`
  const cached = FRAME_CACHE.get(key)
  if (cached) return cached
  const url = color ? frameImageUrl(seriesId, index) : `${API}/series/${encodeURIComponent(seriesId)}/frames/${index}`
  const response = await apiFetch(url, { signal })
  const frame = color ? await parseImageFrame(seriesId, response) : await parseFrame(seriesId, response)
  cacheFrame(key, frame)
  return frame
}

/** Error text: module-specific codes first (`imaging:errors.<code>`), then the common ones. */
export function imagingError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const own = t(`imaging:errors.${error.code}`, { defaultValue: '' })
    if (own) return own
  }
  return errorMessage(error, t)
}
