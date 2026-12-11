/**
 * Share or download an original file (Web Share API with files).
 * `canShareFile` decides at render whether „Teilen“ is offered: browsers without file sharing (desktop Firefox,
 * the Android WebView of the app shell) only get „Herunterladen“.
 */
import { apiFetch } from '@/core/api'

/** `?download=true` makes the backend answer with `Content-Disposition: attachment`. */
export function downloadUrl(url: string): string {
  return `${url}${url.includes('?') ? '&' : '?'}download=true`
}

/** True when this browser can hand a file with this name and type to the system share sheet. */
export function canShareFile(name: string, mime: string): boolean {
  if (typeof navigator === 'undefined' || typeof navigator.share !== 'function' || typeof navigator.canShare !== 'function') return false
  try {
    return navigator.canShare({ files: [new File([], name, { type: mime })] })
  } catch {
    return false
  }
}

/** Load the original (same origin, with the session cookie) as a `File` with its own name and type. */
export async function fetchFile(url: string, name: string, mime: string): Promise<File> {
  const response = await apiFetch(url, { credentials: 'include' })
  const blob = await response.blob()
  return new File([blob], name, { type: mime || blob.type })
}

/** The user closed the share sheet: not an error. */
export function isAbortError(error: unknown): boolean {
  return typeof error === 'object' && error !== null && (error as { name?: unknown }).name === 'AbortError'
}

/** Start a download through a temporary `<a download>` (fallback when sharing fails). */
export function startDownload(url: string, name: string): void {
  const link = document.createElement('a')
  link.href = downloadUrl(url)
  link.download = name
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
}
