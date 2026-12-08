/** Opt-in switch for the offline copy of the emergency summary on this device, with a plain explanation. */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDateTime } from '@/core/format'
import { Checkbox, Panel, useToast } from '@/core/ui'
import type { Summary } from './api'
import { disable, enable, isEnabled, loadSnapshot } from './offline'

export const offlineKey = (personId: string) => ['emergency', 'offline', personId] as const

export function OfflinePanel({ personId, summary, dataUpdatedAt }: { personId: string; summary: Summary | null; dataUpdatedAt: number }) {
  const { t } = useTranslation('emergency')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [enabled, setEnabled] = useState(() => isEnabled(personId))
  const [busy, setBusy] = useState(false)

  useEffect(() => setEnabled(isEnabled(personId)), [personId])

  const snapshot = useQuery({
    queryKey: offlineKey(personId),
    queryFn: () => loadSnapshot(personId),
    enabled,
    staleTime: 0,
  })
  const { refetch } = snapshot

  // every successful online load refreshes the stored copy -> show the new "Stand"
  useEffect(() => {
    if (enabled && dataUpdatedAt) void refetch()
  }, [enabled, dataUpdatedAt, refetch])

  const toggle = async (next: boolean) => {
    setBusy(true)
    try {
      if (next) await enable(personId, summary)
      else await disable(personId)
      setEnabled(next)
      await queryClient.invalidateQueries({ queryKey: offlineKey(personId) })
      toast(t(next ? 'offline.enabledToast' : 'offline.disabledToast'))
    } catch {
      toast(t('offline.storageError'), { tone: 'info' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title={t('offline.title')} className="emg-offline no-print">
      <Checkbox
        label={t('offline.toggle')}
        checked={enabled}
        disabled={busy}
        onChange={(e) => void toggle(e.target.checked)}
      />
      <ul className="emg-offline-facts small muted">
        <li>{t('offline.explainWhat')}</li>
        <li>{t('offline.explainWhere')}</li>
        <li>{t('offline.explainWhen')}</li>
        <li>{t('offline.explainDelete')}</li>
      </ul>
      {enabled && (
        <p className="small" role="status">
          {snapshot.data ? t('offline.savedAt', { date: formatDateTime(snapshot.data.savedAt) }) : t('offline.notSavedYet')}
        </p>
      )}
    </Panel>
  )
}
