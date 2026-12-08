import { describe, expect, it, vi } from 'vitest'
import { planUpload, relativePath, uploadDicom, type UploadProgress } from './upload'

function file(name: string, size: number, rel?: string): File {
  const f = new File([new Uint8Array(size)], name)
  if (rel) Object.defineProperty(f, 'webkitRelativePath', { value: rel })
  return f
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

interface Call {
  method: string
  path: string
  body: unknown
}

function fakeServer(maxRequestBytes: number, { mismatchAt }: { mismatchAt?: { offset: number; size: number } } = {}) {
  const calls: Call[] = []
  let mismatchSent = false
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    const method = init?.method ?? 'GET'
    calls.push({ method, path: url.pathname + url.search, body: init?.body })
    if (method === 'POST' && url.pathname === '/api/v1/imaging/uploads') {
      return json({ id: 'u1', personId: 'p1', fileCount: 0, sizeBytes: 0, maxRequestBytes }, 201)
    }
    if (method === 'POST' && url.pathname === '/api/v1/imaging/uploads/u1/files') return json({ fileCount: 1, sizeBytes: 1, received: 1 })
    if (method === 'PUT' && url.pathname === '/api/v1/imaging/uploads/u1/chunk') {
      const offset = Number(url.searchParams.get('offset'))
      if (mismatchAt && offset === mismatchAt.offset && !mismatchSent) {
        mismatchSent = true
        return json({ detail: { code: 'offset_mismatch', message: 'x', size: mismatchAt.size } }, 409)
      }
      return json({ fileCount: 1, sizeBytes: 1, received: 1 })
    }
    if (method === 'POST' && url.pathname === '/api/v1/imaging/uploads/u1/commit') return json({ jobId: 'j1', uploadId: 'u1' }, 202)
    if (method === 'DELETE') return new Response(null, { status: 204 })
    return json({ detail: { code: 'not_found', message: 'nope' } }, 404)
  })
  return { calls, spy }
}

describe('upload planning', () => {
  it('batches small files by size and count and separates large files', () => {
    const files = [file('a', 4), file('b', 4), file('c', 4), file('big', 35)]
    const plan = planUpload(files, 10)
    expect(plan.batches.map((b) => b.map((f) => f.name))).toEqual([['a', 'b'], ['c']])
    expect(plan.large.map((f) => f.name)).toEqual(['big'])
    const many = Array.from({ length: 450 }, (_, i) => file(`f${i}`, 1))
    expect(planUpload(many, 1e9).batches.map((b) => b.length)).toEqual([200, 200, 50])
  })

  it('keeps the folder structure from the folder picker', () => {
    expect(relativePath(file('IM0001', 1, 'CD/DICOM/IM0001'))).toBe('CD/DICOM/IM0001')
    expect(relativePath(file('x.zip', 1))).toBe('x.zip')
  })
})

describe('uploadDicom', () => {
  it('sends batches, chunks large files, resumes after offset_mismatch and commits', async () => {
    const server = fakeServer(10, { mismatchAt: { offset: 10, size: 20 } })
    const progress: UploadProgress[] = []
    const files = [file('IM1', 4, 'CD/IM1'), file('IM2', 4, 'CD/IM2'), file('IM3', 4, 'CD/IM3'), file('cd.zip', 35)]
    const result = await uploadDicom('p1', files, { onProgress: (p) => progress.push(p) })
    expect(result).toEqual({ uploadId: 'u1', jobId: 'j1' })

    expect(server.calls[0]).toMatchObject({ method: 'POST', path: '/api/v1/imaging/uploads' })
    expect(JSON.parse(String(server.calls[0].body))).toEqual({ personId: 'p1' })
    const batches = server.calls.filter((c) => c.path === '/api/v1/imaging/uploads/u1/files')
    expect(batches).toHaveLength(2)
    const first = batches[0].body as FormData
    expect(first.getAll('paths')).toEqual(['CD/IM1', 'CD/IM2'])
    expect(first.getAll('files')).toHaveLength(2)

    const chunks = server.calls.filter((c) => c.method === 'PUT').map((c) => new URL(c.path, 'http://x').searchParams.get('offset'))
    expect(chunks).toEqual(['0', '10', '20', '30'])
    const sizes = server.calls.filter((c) => c.method === 'PUT').map((c) => (c.body as Blob).size)
    expect(sizes).toEqual([10, 10, 10, 5])
    expect(server.calls.at(-1)).toMatchObject({ method: 'POST', path: '/api/v1/imaging/uploads/u1/commit' })

    const last = progress.at(-1)!
    expect(last.phase).toBe('commit')
    expect(last.sentBytes).toBe(47)
    expect(last.totalBytes).toBe(47)
    expect(last.sentFiles).toBe(4)
  })

  it('deletes the upload session when aborted', async () => {
    const server = fakeServer(10)
    const controller = new AbortController()
    const promise = uploadDicom('p1', [file('a', 4), file('b', 40)], {
      signal: controller.signal,
      onProgress: (p) => {
        if (p.sentFiles === 1) controller.abort()
      },
    })
    await expect(promise).rejects.toThrow()
    await vi.waitFor(() => expect(server.calls.some((c) => c.method === 'DELETE' && c.path === '/api/v1/imaging/uploads/u1')).toBe(true))
    expect(server.calls.some((c) => c.path.endsWith('/commit'))).toBe(false)
  })
})
