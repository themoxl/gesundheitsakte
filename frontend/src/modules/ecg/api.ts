import { api, apiFetch, ApiError, unwrap, type Schemas } from '@/core/api'

export type EcgExam = Schemas['EcgRead']
export type EcgWrite = Schemas['EcgWrite']
export type EcgKind = EcgExam['kind']
export type EcgWaveform = Schemas['EcgWaveform']
export const KINDS: EcgKind[] = ['resting', 'stress', 'holter', 'wearable', 'other']
export const METRICS = [
  { key: 'heartRateBpm', unit: '/min' },
  { key: 'prMs', unit: 'ms' },
  { key: 'qrsMs', unit: 'ms' },
  { key: 'qtMs', unit: 'ms' },
  { key: 'qtcMs', unit: 'ms' },
  { key: 'axisDeg', unit: '°' },
  { key: 'durationMinutes', unit: 'min' },
] as const

export const ecgKeys = {
  all: ['ecg'] as const,
  list: (personId: string) => ['ecg', 'list', personId] as const,
  waveform: (id: string) => ['ecg', 'waveform', id] as const,
}
export const listExams = (personId: string) => unwrap(api.GET('/api/v1/ecg', { params: { query: { person_id: personId, limit: 1000 } } }))
export const createExam = (personId: string, body: EcgWrite) => unwrap(api.POST('/api/v1/ecg', { body: { ...body, personId } }))
export const updateExam = (examId: string, body: EcgWrite) => unwrap(api.PUT('/api/v1/ecg/{exam_id}', { params: { path: { exam_id: examId } }, body }))
export async function deleteExam(examId: string) {
  const { response, error } = await api.DELETE('/api/v1/ecg/{exam_id}', { params: { path: { exam_id: examId } } })
  if (!response.ok) throw ApiError.from(response.status, error)
}
export const linkReport = (examId: string, documentId: string) => unwrap(api.POST('/api/v1/ecg/{exam_id}/reports', { params: { path: { exam_id: examId } }, body: { documentId } }))
export const unlinkReport = (examId: string, documentId: string) => unwrap(api.DELETE('/api/v1/ecg/{exam_id}/reports/{document_id}', { params: { path: { exam_id: examId, document_id: documentId } } }))
export const listDocuments = (personId: string) => unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))
export const getWaveform = (examId: string) => unwrap(api.GET('/api/v1/ecg/{exam_id}/waveform', { params: { path: { exam_id: examId } } }))
export async function uploadWaveform(examId: string, file: File): Promise<EcgExam> {
  const form = new FormData()
  form.append('file', file, file.name)
  const response = await apiFetch(`/api/v1/ecg/${examId}/waveform`, { method: 'PUT', body: form })
  return response.json() as Promise<EcgExam>
}
