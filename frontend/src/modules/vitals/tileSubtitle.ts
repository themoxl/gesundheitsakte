/** Quick capture tiles: last value of the type as second line ("128/82 mmHg · 02.12.2026"), no judgement. */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { getOverview, vitalsKeys, type VitalSlug } from './api'
import { measurementText } from './format'

function useLastValue(type: VitalSlug, personId: string | null): string | null {
  const { t } = useTranslation('vitals')
  const overview = useQuery({
    queryKey: vitalsKeys.overview(personId ?? ''),
    queryFn: () => getOverview(personId!),
    enabled: personId !== null,
  })
  const latest = (Array.isArray(overview.data) ? overview.data : []).find((o) => o.type === type)?.latest
  if (!personId || !latest) return null
  return `${measurementText(latest, t)} · ${formatDate(latest.at)}`
}

export const useBpSubtitle = (personId: string | null) => useLastValue('bp', personId)
export const useWeightSubtitle = (personId: string | null) => useLastValue('weight', personId)
export const useTemperatureSubtitle = (personId: string | null) => useLastValue('temperature', personId)
export const useSpo2Subtitle = (personId: string | null) => useLastValue('spo2', personId)
export const usePulseSubtitle = (personId: string | null) => useLastValue('pulse', personId)
