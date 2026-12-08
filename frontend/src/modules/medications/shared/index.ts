/**
 * Shared frontend pieces of the medication area. Pharmacy may import from here (one-way); this folder never
 * imports from the pharmacy module.
 */
export { BarcodeScanner, type BarcodeScannerProps } from './scanner/BarcodeScanner'
export { createDetector, type CodeDetector, type DetectedCode, type ScanFormat } from './scanner/detector'
export { formatExpiry, formatPzn } from './format'
