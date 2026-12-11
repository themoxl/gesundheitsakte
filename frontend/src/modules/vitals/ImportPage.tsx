/** Import page: table wizard (XLSX/CSV) and Apple Health export; right sidebar: import history with undo. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDateTime } from '@/core/format'
import { AreaNavButton, ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, LoadingLine, PersonBadge, Tabs, useToast } from '@/core/ui'
import { AppleHealthImport } from './AppleHealthImport'
import { deleteImport, invalidateVitals, listImports, vitalsError, vitalsKeys, type ImportRecord } from './api'
import { ImportWizard } from './ImportWizard'
import './vitals.css'

function History({ personId, canWrite, onNotes, onRemoved }: { personId: string; canWrite: boolean; onNotes: (record: ImportRecord) => void; onRemoved: (id: string) => void }) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [undo, setUndo] = useState<ImportRecord | null>(null)
  const imports = useQuery({ queryKey: vitalsKeys.imports(personId), queryFn: () => listImports(personId) })
  const remove = useMutation({
    mutationFn: (record: ImportRecord) => deleteImport(record.id, record.kind === 'table'),
    onSuccess: async (_result, deleted) => {
      setUndo(null)
      onRemoved(deleted.id)
      await invalidateVitals(queryClient)
      toast(t('history.undone'))
    },
  })
  const items = imports.data?.items ?? []
  return (
    <div className="stack">
      {imports.isPending && <LoadingLine label={t('common:state.loading')} />}
      {imports.isError && <EmptyState compact error icon="info" title={vitalsError(imports.error, t)} action={<Button icon="refresh" onClick={() => void imports.refetch()}>{t('journal.retry')}</Button>} />}
      {imports.isSuccess && items.length === 0 && <p className="muted small">{t('history.empty')}</p>}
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
            <div className="row wrap">
              <Button size="small" variant="ghost" icon="note" onClick={() => onNotes(record)} aria-label={t('history.notesFor', { file: record.filename })}>{t('common:shell.tabs.notes')}</Button>
              {canWrite && record.kind === 'table' && record.status === 'done' && (
                <Button size="small" variant="ghost" icon="trash" onClick={() => setUndo(record)}>{t('history.undo')}</Button>
              )}
            </div>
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
  const { openContext } = useLayout()
  const [contextTab, setContextTab] = useState('details')
  const [record, setRecord] = useState<ImportRecord | null>(null)
  useEffect(() => { setRecord(null); setContextTab('details') }, [personId])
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
      actions={<><PersonBadge name={person.displayName} color={person.color} /><Button icon="timeline" onClick={() => { setContextTab('details'); openContext() }}>{t('history.show')}</Button></>}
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
      <ContextPanel active={contextTab} onActiveChange={setContextTab} tabs={[
        { id: 'details', label: t('history.title'), content: <History personId={person.id} canWrite={canWrite} onNotes={(next) => { setRecord(next); setContextTab('notes'); openContext() }} onRemoved={(id) => setRecord((previous) => previous?.id === id ? null : previous)} /> },
        { id: 'notes', content: record && record.personId === person.id ? <div className="stack"><h3>{record.filename}</h3><NotesPanel key={record.id} targetType="vitals_import" targetId={record.id} canWrite={canWrite} /></div> : <p className="small muted">{t('history.selectHint')}</p> },
      ]} />
    </Page>
  )
}
