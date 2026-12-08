import type { TFunction } from 'i18next'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { clearFrameCache, fetchFrame, frameImageUrl, parseImageFrame } from './api'
import { photometricLabel } from './SeriesList'
import { startingSeries } from './windowing'

const PNG = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])

function imageResponse(headers: Record<string, string> = {}): Response {
  return new Response(PNG, {
    status: 200,
    headers: {
      'Content-Type': 'image/png',
      'X-Width': '4',
      'X-Height': '3',
      'X-Spacing-X': '1',
      'X-Spacing-Y': '1',
      'X-Plane': '',
      'X-Color': '1',
      'X-Photometric': 'YBR_FULL_422',
      'X-Index': '1',
      'X-Count': '3',
      'X-Instance-Number': '2',
      'X-Sop-Uid': 'sop-vrt-1',
      'X-Frame': '0',
      ...headers,
    },
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  clearFrameCache()
})

describe('color frames', () => {
  it('parses the PNG frame into a drawable image without pixels or window', async () => {
    const bitmap = { width: 4, height: 3, close: vi.fn() }
    const decode = vi.fn(async () => bitmap)
    vi.stubGlobal('createImageBitmap', decode)
    const frame = await parseImageFrame('vrt', imageResponse())
    expect(decode).toHaveBeenCalledTimes(1)
    expect(frame).toMatchObject({
      seriesId: 'vrt',
      color: true,
      image: bitmap,
      photometric: 'YBR_FULL_422',
      cols: 4,
      rows: 3,
      index: 1,
      count: 3,
      instanceNumber: 2,
      sopUid: 'sop-vrt-1',
      frame: 0,
      inverted: false,
    })
    expect(frame.pixels).toHaveLength(0)
  })

  it('rejects missing dimensions and undecodable images with imaging error codes', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 4, height: 3 })))
    await expect(parseImageFrame('vrt', imageResponse({ 'X-Width': '' }))).rejects.toMatchObject({ code: 'frame_incomplete' })
    vi.stubGlobal('createImageBitmap', vi.fn(async () => Promise.reject(new Error('broken'))))
    await expect(parseImageFrame('vrt', imageResponse())).rejects.toMatchObject({ code: 'frame_decode_failed' })
  })

  it('loads color series from the image endpoint and grayscale series from the float32 endpoint', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 4, height: 3 })))
    const api = installFakeApi({
      'GET /api/v1/imaging/series/*': (call) =>
        call.path.endsWith('/image')
          ? imageResponse()
          : new Response(new Float32Array(12).buffer, { headers: { 'X-Width': '4', 'X-Height': '3', 'X-Center': '1', 'X-Window': '2' } }),
    })
    const color = await fetchFrame('vrt', 1, undefined, true)
    const gray = await fetchFrame('t2', 1)
    expect(api.calls.map((c) => c.path)).toEqual(['/api/v1/imaging/series/vrt/frames/1/image', '/api/v1/imaging/series/t2/frames/1'])
    expect(color.color).toBe(true)
    expect(gray).toMatchObject({ color: false, image: null, defaultCenter: 1, defaultWidth: 2 })
    expect(gray.pixels).toHaveLength(12)
    // cached per kind: the same index again needs no request
    await fetchFrame('vrt', 1, undefined, true)
    expect(api.calls).toHaveLength(2)
    expect(frameImageUrl('a b', 3)).toBe('/api/v1/imaging/series/a%20b/frames/3/image')
  })

  it('labels the kind of pixels', () => {
    const t = ((key: string, options?: { name?: string }) => (options?.name ? `${key}:${options.name}` : key)) as unknown as TFunction
    expect(photometricLabel({ photometric: 'RGB', color: true }, t)).toBe('color.label:RGB')
    expect(photometricLabel({ photometric: 'PALETTE COLOR', color: true }, t)).toBe('color.label:color.palette')
    expect(photometricLabel({ photometric: 'MONOCHROME2', color: false }, t)).toBe('color.gray:MONOCHROME2')
    expect(photometricLabel({ photometric: null, color: false }, t)).toBe('color.grayPlain')
  })

  it('starts with a grayscale stack, a color series only when there is nothing else', () => {
    const vrt = { label: 'VRT farbig', orientation: '', frameCount: 38, color: true }
    const ct = { label: 'Thorax 1.0 B31f', orientation: 'axial', frameCount: 120, color: false }
    expect(startingSeries([vrt, ct])).toBe(ct)
    expect(startingSeries([vrt])).toBe(vrt)
  })
})
