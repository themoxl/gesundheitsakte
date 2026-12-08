/**
 * Round trip with the real ZXing WebAssembly (no camera): encode synthetic package codes and a BMP page as
 * DataMatrix, decode them with the same text mode the barcode-detector ponyfill uses ("Plain"), and check that
 * the raw string the scanner sends to the backend keeps the IFA/GS1 separators and the Latin-1 umlauts.
 */
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { beforeAll, describe, expect, it } from 'vitest'
import { prepareZXingModule, readBarcodes, writeBarcode } from 'zxing-wasm/full'

const RS = '\x1e'
const GS = '\x1d'
const EOT = '\x04'

beforeAll(async () => {
  const require = createRequire(import.meta.url)
  const wasmBinary = readFileSync(require.resolve('zxing-wasm/full/zxing_full.wasm'))
  await prepareZXingModule({ overrides: { wasmBinary: new Uint8Array(wasmBinary).buffer }, fireImmediately: true })
}, 30000)

async function roundTrip(text: string, options: Parameters<typeof writeBarcode>[1] = { format: 'DataMatrix' }) {
  const written = await writeBarcode(text, options)
  expect(written.error).toBe('')
  const bytes = new Uint8Array(await (written.image as Blob).arrayBuffer())
  const results = await readBarcodes(bytes, { formats: ['DataMatrix'], textMode: 'Plain', tryHarder: true })
  expect(results).toHaveLength(1)
  return results[0].text
}

describe('ZXing DataMatrix round trip', () => {
  it('keeps the IFA format 06 separators (RS/GS/EOT)', async () => {
    const ifa = `[)>${RS}06${GS}9N110123456224${GS}1TCH-4711${GS}D270300${GS}SSER1${RS}${EOT}`
    expect(await roundTrip(ifa)).toBe(ifa)
  }, 30000)

  it('keeps GS1 group separators between variable fields', async () => {
    const gs1 = `0104150012345623172703311010LOT${GS}21SN0001`
    expect(await roundTrip(gs1)).toContain(`LOT${GS}21SN0001`)
  }, 30000)

  it('decodes a Latin-1 BMP page with umlauts', async () => {
    const xml = '<MP v="028" U="ABC" l="de-DE"><P g="Mara" f="Beispiel" b="19840514"/><A n="Praxis Müller" t="2026-11-02T10:00:00"/></MP>'
    expect(await roundTrip(xml)).toBe(xml) // non-ASCII without ECI = ISO-8859-1 (DataMatrix default)
  }, 30000)
})
