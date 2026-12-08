/**
 * Barcode detection in the browser: `barcode-detector` (BarcodeDetector API ponyfill) on top of ZXing
 * WebAssembly (plan.md §10). The `.wasm` file is bundled and served by the app itself (no CDN; the CSP allows
 * `'wasm-unsafe-eval'`). The library is loaded lazily on first use so pages without a scanner stay small.
 *
 * The scanner sends the decoded text unchanged to the backend (IFA/GS1/Code 39/BMP parsing happens there).
 * ZXing decodes DataMatrix without ECI as ISO-8859-1, so BMP umlauts arrive correctly in `rawValue`.
 */
import wasmUrl from 'zxing-wasm/reader/zxing_reader.wasm?url'

export type ScanFormat = 'data_matrix' | 'code_39' | 'pzn' | 'ean_13' | 'ean_8' | 'code_128' | 'qr_code'

export interface DetectedCode {
  rawValue: string
  format: string
}

export interface CodeDetector {
  detect: (source: ImageBitmapSource | HTMLVideoElement) => Promise<DetectedCode[]>
}

let prepared: Promise<void> | null = null

async function prepare() {
  const { prepareZXingModule } = await import('barcode-detector/ponyfill')
  prepareZXingModule({
    overrides: {
      locateFile: (path: string, prefix: string) => (path.endsWith('.wasm') ? wasmUrl : prefix + path),
    },
  })
}

/** Create a detector for the given formats (ZXing ponyfill, self-hosted wasm). */
export async function createDetector(formats: ScanFormat[]): Promise<CodeDetector> {
  prepared ??= prepare()
  await prepared
  const { BarcodeDetector } = await import('barcode-detector/ponyfill')
  const detector = new BarcodeDetector({ formats })
  return {
    detect: async (source) => {
      const found = await detector.detect(source as never)
      return found.map((code) => ({ rawValue: code.rawValue, format: code.format }))
    },
  }
}
