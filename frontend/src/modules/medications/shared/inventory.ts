import { queryOptions } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '@/core/api'

export type PharmacyInventory = Schemas['PharmacyInventory']

export const inventoryQuery = (medicationId: string) => queryOptions({
  queryKey: ['pharmacy', 'inventory', medicationId] as const,
  queryFn: () => unwrap(api.GET('/api/v1/pharmacy/medications/{medication_id}/inventory', {
    params: { path: { medication_id: medicationId } },
  })),
})
