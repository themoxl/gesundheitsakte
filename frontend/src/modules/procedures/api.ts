/** Data access of the procedures module (typed client generated from the backend, `pnpm gen:api`). */
import { api, ApiError, unwrap, type Schemas } from '@/core/api'

export type Procedure = Schemas['ProcedureRead']
export type ProcedureCreate = Schemas['ProcedureCreate']
export type ProcedureUpdate = Schemas['ProcedureUpdate']
export type ProcedureKind = Procedure['kind']
export type ImagingStudyRef = Schemas['ImagingStudyRef']

export const KINDS: ProcedureKind[] = ['mri', 'ct', 'xray', 'ultrasound', 'endoscopy', 'surgery', 'function_test', 'other']

/** Query keys: first element = module id. Mutations also invalidate ['thea'] (thea.md §8). */
export const procedureKeys = {
  all: ['procedures'] as const,
  list: (personId: string) => ['procedures', 'list', personId] as const,
  detail: (procedureId: string) => ['procedures', 'detail', procedureId] as const,
  imaging: (personId: string) => ['procedures', 'imaging-studies', personId] as const,
  documents: (personId: string) => ['procedures', 'documents', personId] as const,
}

export const listProcedures = (personId: string) =>
  unwrap(api.GET('/api/v1/procedures', { params: { query: { person_id: personId, limit: 1000 } } }))

export const getProcedure = (procedureId: string) =>
  unwrap(api.GET('/api/v1/procedures/{procedure_id}', { params: { path: { procedure_id: procedureId } } }))

export const createProcedure = (body: ProcedureCreate) => unwrap(api.POST('/api/v1/procedures', { body }))

export const updateProcedure = (procedureId: string, body: ProcedureUpdate) =>
  unwrap(api.PATCH('/api/v1/procedures/{procedure_id}', { params: { path: { procedure_id: procedureId } }, body }))

export async function deleteProcedure(procedureId: string): Promise<void> {
  const { response, error } = await api.DELETE('/api/v1/procedures/{procedure_id}', {
    params: { path: { procedure_id: procedureId } },
  })
  if (!response.ok) throw ApiError.from(response.status, error)
}

export const addReport = (procedureId: string, documentId: string) =>
  unwrap(
    api.POST('/api/v1/procedures/{procedure_id}/reports', {
      params: { path: { procedure_id: procedureId } },
      body: { documentId },
    }),
  )

export const removeReport = (procedureId: string, documentId: string) =>
  unwrap(
    api.DELETE('/api/v1/procedures/{procedure_id}/reports/{document_id}', {
      params: { path: { procedure_id: procedureId, document_id: documentId } },
    }),
  )

/** Imaging studies of the person (via the `imaging_study` entity type; `available: false` without imaging module). */
export const listImagingStudies = (personId: string) =>
  unwrap(api.GET('/api/v1/procedures/imaging-studies', { params: { query: { person_id: personId } } }))

export const addImagingStudy = (procedureId: string, studyId: string) =>
  unwrap(
    api.POST('/api/v1/procedures/{procedure_id}/imaging-studies', {
      params: { path: { procedure_id: procedureId } },
      body: { studyId },
    }),
  )

export const removeImagingStudy = (procedureId: string, studyId: string) =>
  unwrap(
    api.DELETE('/api/v1/procedures/{procedure_id}/imaging-studies/{study_id}', {
      params: { path: { procedure_id: procedureId, study_id: studyId } },
    }),
  )

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))

/** Field names of a 422 validation error (`loc: ['body', 'performedOn']`), to mark the matching inputs. */
export function invalidFields(error: unknown): Set<string> {
  const fields = new Set<string>()
  if (error instanceof ApiError && error.code === 'validation_error') {
    const errors = (error.detail.errors as Array<{ loc?: unknown[] }> | undefined) ?? []
    for (const entry of errors) {
      const last = entry.loc?.[entry.loc.length - 1]
      if (typeof last === 'string') fields.add(last)
    }
  }
  return fields
}
