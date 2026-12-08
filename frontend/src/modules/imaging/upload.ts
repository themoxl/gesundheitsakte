/**
 * Chunked DICOM upload (folder of a CD, many files, or a large ZIP) staying below the server body limit:
 *
 *   POST /uploads {personId}                      -> { id, maxRequestBytes }
 *   POST /uploads/{id}/files  (multipart batches)  small files, `files` + `paths` (relative path)
 *   PUT  /uploads/{id}/chunk?path=&offset=         files larger than maxRequestBytes, raw chunks
 *                                                  (409 offset_mismatch -> resume at detail.size)
 *   POST /uploads/{id}/commit                      -> { jobId } (import job, progress via /api/v1/jobs)
 *
 * Aborting deletes the upload session on the server (best effort).
 */
import { apiFetch, ApiError } from '@/core/api'
import { API } from './api'

export const MAX_FILES_PER_BATCH = 200
export const MAX_CHUNK_BYTES = 8 * 1024 * 1024

export interface UploadProgress {
  phase: 'prepare' | 'upload' | 'commit'
  sentBytes: number
  totalBytes: number
  sentFiles: number
  totalFiles: number
}

export interface UploadOptions {
  onProgress?: (progress: UploadProgress) => void
  signal?: AbortSignal
}

export interface UploadResult {
  uploadId: string
  jobId: string
}

interface UploadSession {
  id: string
  maxRequestBytes: number
}

/** Relative path of a picked file (folder picker keeps the folder structure). */
export function relativePath(file: File): string {
  const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath
  return rel && rel.length > 0 ? rel : file.name
}

export interface UploadPlan {
  batches: File[][]
  large: File[]
}

/** Split files into multipart batches (≤ limit bytes, ≤ MAX_FILES_PER_BATCH) and large files (chunked). */
export function planUpload(files: File[], limit: number): UploadPlan {
  const batches: File[][] = []
  const large: File[] = []
  let current: File[] = []
  let size = 0
  for (const file of files) {
    if (file.size > limit) {
      large.push(file)
      continue
    }
    if (current.length && (size + file.size > limit || current.length >= MAX_FILES_PER_BATCH)) {
      batches.push(current)
      current = []
      size = 0
    }
    current.push(file)
    size += file.size
  }
  if (current.length) batches.push(current)
  return { batches, large }
}

function checkAbort(signal?: AbortSignal) {
  if (signal?.aborted) throw new DOMException('Upload aborted', 'AbortError')
}

export async function uploadDicom(personId: string, files: File[], options: UploadOptions = {}): Promise<UploadResult> {
  const { onProgress, signal } = options
  const totalBytes = files.reduce((sum, f) => sum + f.size, 0)
  const progress: UploadProgress = { phase: 'prepare', sentBytes: 0, totalBytes, sentFiles: 0, totalFiles: files.length }
  const report = () => onProgress?.({ ...progress })
  report()
  const created = await apiFetch(`${API}/uploads`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ personId }),
    signal,
  })
  const session = (await created.json()) as UploadSession
  const base = `${API}/uploads/${encodeURIComponent(session.id)}`
  const limit = Math.max(1, session.maxRequestBytes || MAX_CHUNK_BYTES)
  try {
    progress.phase = 'upload'
    report()
    const plan = planUpload(files, limit)
    for (const batch of plan.batches) {
      checkAbort(signal)
      const form = new FormData()
      for (const file of batch) {
        form.append('files', file, relativePath(file))
        form.append('paths', relativePath(file))
      }
      await apiFetch(`${base}/files`, { method: 'POST', body: form, signal })
      progress.sentFiles += batch.length
      progress.sentBytes += batch.reduce((sum, f) => sum + f.size, 0)
      report()
    }
    const chunkSize = Math.max(1, Math.min(limit, MAX_CHUNK_BYTES))
    for (const file of plan.large) {
      const path = relativePath(file)
      let offset = 0
      let resumes = 0
      while (offset < file.size) {
        checkAbort(signal)
        const end = Math.min(file.size, offset + chunkSize)
        try {
          await apiFetch(`${base}/chunk?path=${encodeURIComponent(path)}&offset=${offset}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: file.slice(offset, end),
            signal,
          })
        } catch (error) {
          const size = error instanceof ApiError && error.code === 'offset_mismatch' ? Number(error.detail.size) : NaN
          if (Number.isFinite(size) && size >= 0 && size <= file.size && resumes < 5) {
            progress.sentBytes += size - offset
            offset = size
            resumes += 1
            report()
            continue
          }
          throw error
        }
        progress.sentBytes += end - offset
        offset = end
        report()
      }
      progress.sentFiles += 1
      report()
    }
    checkAbort(signal)
    progress.phase = 'commit'
    report()
    const committed = await apiFetch(`${base}/commit`, { method: 'POST', signal })
    const started = (await committed.json()) as { jobId: string; uploadId: string }
    return { uploadId: session.id, jobId: started.jobId }
  } catch (error) {
    // best effort: remove the partial upload on the server
    void apiFetch(base, { method: 'DELETE' }).catch(() => undefined)
    throw error
  }
}
