/**
 * Emergency summary while the server is unreachable (the shell renders only this route offline): the offline
 * copies saved on this device (opt-in per person, see `offline.ts`). Read-only, no Thea, no notes, no edit form.
 */
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDateTime } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { EmptyState, LoadingLine, PersonBadge, Select } from '@/core/ui'
import { OfflineBanner } from './OfflineBanner'
import { enabledPersonIds, loadSnapshot, type Snapshot } from './offline'
import { SummarySections } from './SummarySections'
import './emergency.css'

async function loadSnapshots(): Promise<Snapshot[]> {
  const snapshots = await Promise.all(enabledPersonIds().map((id) => loadSnapshot(id).catch(() => null)))
  return snapshots.filter((s): s is Snapshot => s !== null)
}

export function OfflineEmergency() {
  const { t } = useTranslation('emergency')
  const snapshots = useQuery({ queryKey: ['emergency', 'offline-snapshots'], queryFn: loadSnapshots, retry: false })
  const [chosen, setChosen] = useState<string | null>(null)
  const list = snapshots.data ?? []
  const current = list.find((s) => s.personId === chosen) ?? list[0] ?? null

  if (snapshots.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (!current) {
    return (
      <Page title={t('nav.title')}>
        <EmptyState icon="alert" title={t('offline.noneTitle')} text={t('offline.noneText')} />
      </Page>
    )
  }
  const person = current.summary.person
  return (
    <Page
      title={t('nav.title')}
      actions={
        list.length > 1 ? (
          <Select
            aria-label={t('offline.choosePerson')}
            value={current.personId}
            onChange={(e) => setChosen(e.target.value)}
            options={list.map((s) => ({ value: s.personId, label: s.summary.person.displayName }))}
          />
        ) : (
          <PersonBadge name={person.displayName} color={person.color} />
        )
      }
    >
      <div className="emg-layout">
        <OfflineBanner savedAt={current.savedAt} />
        <p className="muted small emg-generated">{t('generatedAt', { date: formatDateTime(current.summary.generatedAt) })}</p>
        <SummarySections sections={current.summary.sections} />
      </div>
    </Page>
  )
}
