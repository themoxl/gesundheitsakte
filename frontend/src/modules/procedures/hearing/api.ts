import { api, unwrap } from '@/core/api'
import type { HearingMeasurements } from './types'

const endpoint = '/api/v1/procedures/{procedure_id}/hearing'
const params = (procedureId: string) => ({ path: { procedure_id: procedureId } })

export const hearingKey = (procedureId: string) => ['procedures', 'hearing', procedureId] as const

export const getHearing = (procedureId: string) =>
  unwrap(api.GET(endpoint, { params: params(procedureId) }))

export const saveHearing = (procedureId: string, values: HearingMeasurements) =>
  unwrap(api.PUT(endpoint, { params: params(procedureId), body: values }))
