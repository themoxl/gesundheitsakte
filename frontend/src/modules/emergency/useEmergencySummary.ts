import { useQuery } from '@tanstack/react-query'
import { emergencyKeys, isNetworkError, loadSummary } from './api'

/** Emergency summary of a person with the opt-in offline fallback (see `loadSummary`). */
export function useEmergencySummary(personId: string | null) {
  return useQuery({
    queryKey: emergencyKeys.summary(personId ?? ''),
    queryFn: () => loadSummary(personId!),
    enabled: personId !== null,
    retry: (count, error) => isNetworkError(error) && count < 1,
  })
}
