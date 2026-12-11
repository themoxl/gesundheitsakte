/** „Teilen“ / „Herunterladen“ right at the document (page head), with the Web Share API stubbed (jsdom has none). */
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi, type Mock } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { canShareFile, downloadUrl, isAbortError } from './fileShare'
import { fakeDocument } from './testData'

const T = { timeout: 10000 }
const FAILED = 'Teilen hat nicht geklappt – die Datei wird stattdessen heruntergeladen.'

const detail = {
  ...fakeDocument({ kind: 'examination_report', title: 'Synthetischer Hörtest', mime: 'image/jpeg', pageCount: 1, originalFilename: 'hoertest.jpg' }),
  pages: [{ pageNo: 1, width: 595, height: 842, textSource: 'ocr', hasText: false, imageUrl: '/api/v1/documents/d1/pages/1/image' }],
}

function fileApi() {
  return installFakeApi({
    'GET /api/v1/documents/d1': () => detail,
    'GET /api/v1/documents/d1/file': () => new Response('synthetic image bytes', { status: 200, headers: { 'Content-Type': 'image/jpeg' } }),
  })
}

/** Define `navigator.canShare` / `navigator.share` for one test (removed again in afterEach). */
function stubWebShare(canShare: (data?: ShareData) => boolean, share: (data?: ShareData) => Promise<void> = async () => {}) {
  const fns = { canShare: vi.fn(canShare), share: vi.fn(share) }
  Object.defineProperty(navigator, 'canShare', { value: fns.canShare, configurable: true, writable: true })
  Object.defineProperty(navigator, 'share', { value: fns.share, configurable: true, writable: true })
  return fns
}

/** Record programmatic `<a>.click()` (fallback download) instead of letting jsdom navigate. */
function recordLinkClicks() {
  const clicked: { href: string | null; download: string }[] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push({ href: this.getAttribute('href'), download: this.download })
  })
  return clicked
}

async function pageHead() {
  const heading = await screen.findByRole('heading', { level: 1, name: 'Synthetischer Hörtest' }, T)
  return heading.closest('.page-head') as HTMLElement
}

afterEach(() => {
  delete (navigator as unknown as Record<string, unknown>).canShare
  delete (navigator as unknown as Record<string, unknown>).share
})

describe('file share helpers', () => {
  it('builds the download url and recognises a cancelled share sheet', () => {
    expect(downloadUrl('/api/v1/documents/d1/file')).toBe('/api/v1/documents/d1/file?download=true')
    expect(downloadUrl('/x/file?v=2')).toBe('/x/file?v=2&download=true')
    expect(isAbortError(new DOMException('cancelled', 'AbortError'))).toBe(true)
    expect(isAbortError(new DOMException('denied', 'NotAllowedError'))).toBe(false)
    expect(isAbortError(null)).toBe(false)
  })

  it('offers sharing only when the browser can share this file', () => {
    expect(canShareFile('hoertest.jpg', 'image/jpeg')).toBe(false) // jsdom: no Web Share API
    const { canShare } = stubWebShare((data) => data?.files?.[0]?.type === 'image/jpeg')
    expect(canShareFile('hoertest.jpg', 'image/jpeg')).toBe(true)
    expect(canShareFile('daten.bin', 'application/octet-stream')).toBe(false)
    const probe = (canShare.mock.calls[0][0] as ShareData).files?.[0]
    expect(probe?.name).toBe('hoertest.jpg')
  })
})

describe('document detail page: share and download', { timeout: 30000 }, () => {
  it('shows „Herunterladen“ in the page head, without „Teilen“ where files cannot be shared', async () => {
    fileApi()
    renderApp('/documents/d1')
    const head = await pageHead()
    const link = within(head).getByRole('link', { name: 'Herunterladen' })
    expect(link).toHaveAttribute('href', '/api/v1/documents/d1/file?download=true')
    expect(link).toHaveAttribute('download', 'hoertest.jpg')
    expect(within(head).queryByRole('button', { name: 'Teilen' })).not.toBeInTheDocument()
    // the details panel keeps its download link (same component)
    const links = await screen.findAllByRole('link', { name: 'Herunterladen' }, T)
    expect(links.length).toBeGreaterThanOrEqual(2)
    links.forEach((l) => expect(l).toHaveAttribute('href', '/api/v1/documents/d1/file?download=true'))
  })

  it('hides „Teilen“ when canShare rejects the file', async () => {
    fileApi()
    const { canShare } = stubWebShare(() => false)
    renderApp('/documents/d1')
    const head = await pageHead()
    expect(within(head).getByRole('link', { name: 'Herunterladen' })).toBeInTheDocument()
    expect(within(head).queryByRole('button', { name: 'Teilen' })).not.toBeInTheDocument()
    expect(canShare).toHaveBeenCalled()
  })

  it('shares the original as a File with its name and type', async () => {
    const api = fileApi()
    const { canShare, share } = stubWebShare(() => true)
    renderApp('/documents/d1')
    const head = await pageHead()
    await userEvent.click(within(head).getByRole('button', { name: 'Teilen' }))
    await waitFor(() => expect(share).toHaveBeenCalledTimes(1), T)

    const data = share.mock.calls[0][0] as ShareData
    expect(data.title).toBe('Synthetischer Hörtest')
    expect(data.files).toHaveLength(1)
    const file = data.files![0]
    expect(file).toBeInstanceOf(File)
    expect(file.name).toBe('hoertest.jpg')
    expect(file.type).toBe('image/jpeg')
    expect(api.calls.some((c) => c.method === 'GET' && c.path === '/api/v1/documents/d1/file' && !c.query.has('download'))).toBe(true)
    const probe = ((canShare as Mock).mock.calls[0][0] as ShareData).files?.[0]
    expect(probe?.type).toBe('image/jpeg')
  })

  it('does nothing when the share sheet is cancelled', async () => {
    fileApi()
    const clicked = recordLinkClicks()
    const { share } = stubWebShare(
      () => true,
      () => Promise.reject(new DOMException('cancelled', 'AbortError')),
    )
    renderApp('/documents/d1')
    const button = within(await pageHead()).getByRole('button', { name: 'Teilen' })
    await userEvent.click(button)
    await waitFor(() => expect(share).toHaveBeenCalledTimes(1), T)
    await waitFor(() => expect(button).toBeEnabled(), T)
    expect(screen.queryByText(FAILED)).not.toBeInTheDocument()
    expect(clicked).toEqual([])
  })

  it('falls back to the download with a short note when sharing fails', async () => {
    fileApi()
    const clicked = recordLinkClicks()
    stubWebShare(
      () => true,
      () => Promise.reject(new DOMException('denied', 'NotAllowedError')),
    )
    renderApp('/documents/d1')
    await userEvent.click(within(await pageHead()).getByRole('button', { name: 'Teilen' }))
    expect(await screen.findByText(FAILED, {}, T)).toBeInTheDocument()
    expect(clicked).toEqual([{ href: '/api/v1/documents/d1/file?download=true', download: 'hoertest.jpg' }])
  })

  it('falls back to the download when the file cannot be loaded', async () => {
    installFakeApi({
      'GET /api/v1/documents/d1': () => detail,
      'GET /api/v1/documents/d1/file': () =>
        new Response(JSON.stringify({ error: { code: 'file_missing', message: 'missing' } }), { status: 404, headers: { 'Content-Type': 'application/json' } }),
    })
    const clicked = recordLinkClicks()
    const { share } = stubWebShare(() => true)
    renderApp('/documents/d1')
    await userEvent.click(within(await pageHead()).getByRole('button', { name: 'Teilen' }))
    expect(await screen.findByText(FAILED, {}, T)).toBeInTheDocument()
    expect(share).not.toHaveBeenCalled()
    expect(clicked).toHaveLength(1)
  })
})
