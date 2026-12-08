/** Import page: table wizard (XLSX/CSV) and Apple Health export; right sidebar: import history with undo. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, PersonBadge, Tabs, useToast } from '@/core/ui'
import { AppleHealthImport } from './AppleHealthImport'
import { deleteImport, invalidateVitals, listImports, vitalsError, vitalsKeys, type ImportRecord } from './api'
import { ImportWizard } from './ImportWizard'
import './vitals.css'

function History({ personId, canWrite }: { personId: string; canWrite: boolean }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [undo, setUndo] = useState<ImportRecord | null>(null)
  const imports = useQuery({ queryKey: vitalsKeys.imports(personId), queryFn: () => listImports(personId) })
  const remove = useMutation({
    mutationFn: (record: ImportRecord) => deleteImport(record.id, record.kind === 'table'),
    onSuccess: async () => {
      setUndo(null)
      await invalidateVitals(queryClient)
      toast(t('history.undone'))
    },
  })
  const items = imports.data?.items ?? []
  return (
    <div className="stack">
      {items.length === 0 && <p className="muted small">{t('history.empty')}</p>}
      <ul className="list-plain vit-history">
        {items.map((record) => (
          <li key={record.id} className="stack">
            <span>
              <strong>{record.filename}</strong>{' '}
              <Badge tone={record.status === 'done' ? 'ok' : 'info'}>{t(`import.jobStatus.${record.status}`)}</Badge>
            </span>
            <span className="tiny muted">
              {formatDateTime(record.createdAt)} · {t(`history.kind.${record.kind}`, { defaultValue: record.kind })}
              {record.layout ? ` · ${t(`import.layouts.${record.layout}`, { defaultValue: record.layout })}` : ''}
            </span>
            <span className="small">{t('apple.counts', { created: record.createdCount, duplicates: record.duplicateCount, rejected: record.rejectedCount })}</span>
            {canWrite && record.kind === 'table' && record.status === 'done' && (
              <Button size="small" variant="ghost" icon="trash" onClick={() => setUndo(record)}>
                {t('history.undo')}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <Dialog
        open={undo !== null}
        title={t('history.undoTitle')}
        onClose={() => setUndo(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setUndo(null)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => undo && remove.mutate(undo)}>
              {t('history.undoConfirm')}
            </Button>
          </>
        }
      >
        <p>{undo ? t('history.undoText', { file: undo.filename, count: undo.createdCount }) : ''}</p>
        {remove.error && <p className="field-error">{vitalsError(remove.error, t)}</p>}
      </Dialog>
    </div>
  )
}

export default function ImportPage() {
  const { t } = useTranslation('vitals')
  const { person } = useActivePerson()
  const personId = person?.id ?? null
  const [tab, setTab] = useState('table')
  useTheaContext({ module: 'vitals', screen: 'import', personId, viewText: `${t('nav.title')} › ${t('nav.import')}` })
  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const canWrite = person.canWrite ?? false
  return (
    <Page
      title={t('import.title')}
      breadcrumb={
        <>
          <Link to="/vitals">{t('nav.title')}</Link> › {t('nav.import')}
        </>
      }
      actions={<PersonBadge name={person.displayName} color={person.color} />}
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      {!canWrite ? (
        <EmptyState icon="info" title={t('overview.readOnly')} />
      ) : (
        <>
          <Tabs
            label={t('import.title')}
            active={tab}
            onChange={setTab}
            tabs={[
              { id: 'table', label: t('import.tabTable') },
              { id: 'apple', label: t('import.tabApple') },
            ]}
          />
          <div className="vit-tab-body" role="tabpanel">
            {tab === 'table' ? <ImportWizard key={person.id} personId={person.id} /> : <AppleHealthImport key={person.id} personId={person.id} />}
          </div>
        </>
      )}
      <ContextPanel tabs={[{ id: 'details', label: t('history.title'), content: <History personId={person.id} canWrite={canWrite} /> }]} />
    </Page>
  )
}
