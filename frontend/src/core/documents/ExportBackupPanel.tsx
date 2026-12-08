/**
 * Settings › "Export & Sicherung" (admins): structured export download (GET /api/v1/export/download) and
 * backups (GET/POST /api/v1/backup, verify, delete, automatic backups). Restore is offline (`app restore`).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { formatBytes, formatDateTime } from '@/core/format'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, Checkbox, Dialog, EmptyState, Field, Input, KeyValue, LoadingLine, Select, Table, useToast } from '@/core/ui'
import { documentKeys, type BackupOverview } from './api'
import './documents.css'

type ExportFormat = 'zip' | 'csv' | 'json'
const FORMATS: ExportFormat[] = ['zip', 'csv', 'json']

export function exportUrl(personId: string, format: ExportFormat, includeDocuments: boolean): string {
  const params = new URLSearchParams({ format })
  if (personId) params.set('person_id', personId)
  if (format === 'zip' && includeDocuments) params.set('include_documents', 'true')
  return `/api/v1/export/download?${params.toString()}`
}

function ExportSection() {
  const { t } = useTranslation('documents')
  const { isAdmin } = useAuth()
  const { persons, personId: activeId } = useActivePerson()
  const [personId, setPersonId] = useState<string>(activeId ?? (isAdmin ? '' : persons[0]?.id ?? ''))
  const [format, setFormat] = useState<ExportFormat>('zip')
  const [documents, setDocuments] = useState(false)
  useEffect(() => {
    if (!personId && !isAdmin && persons[0]) setPersonId(persons[0].id)
  }, [personId, isAdmin, persons])
  const options = [
    ...(isAdmin ? [{ value: '', label: t('settings.export.allPersons') }] : []),
    ...persons.map((p) => ({ value: p.id, label: p.displayName })),
  ]
  const ready = isAdmin || Boolean(personId)

  return (
    <section aria-labelledby="doc-export-title">
      <h3 id="doc-export-title">{t('settings.export.title')}</h3>
      <p className="small muted">{t('settings.export.intro')}</p>
      <div className="doc-inline">
        <Field label={t('settings.export.person')}>
          <Select value={personId} onChange={(e) => setPersonId(e.target.value)} options={options} />
        </Field>
        <Field label={t('settings.export.format')}>
          <Select value={format} onChange={(e) => setFormat(e.target.value as ExportFormat)} options={FORMATS.map((f) => ({ value: f, label: t(`settings.export.formats.${f}`) }))} />
        </Field>
        {format === 'zip' && <Checkbox label={t('settings.export.documents')} checked={documents} onChange={(e) => setDocuments(e.target.checked)} />}
        {ready && (
          <a className="btn primary" href={exportUrl(personId, format, documents)} download>
            {t('settings.export.download')}
          </a>
        )}
      </div>
    </section>
  )
}

const RUNNING = new Set(['queued', 'running'])

function BackupSection() {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [deleting, setDeleting] = useState<string | null>(null)
  const query = useQuery({
    queryKey: documentKeys.backup,
    queryFn: () => unwrap(api.GET('/api/v1/backup')),
    refetchInterval: (state) => (RUNNING.has((state.state.data as Partial<BackupOverview> | undefined)?.lastJob?.status ?? '') ? 2000 : false),
  })
  const data = query.data as Partial<BackupOverview> | undefined
  const running = RUNNING.has(data?.lastJob?.status ?? '')
  const backups = Array.isArray(data?.backups) ? data.backups : []

  const [wasRunning, setWasRunning] = useState(false)
  useEffect(() => {
    if (running) setWasRunning(true)
    else if (wasRunning) {
      setWasRunning(false)
      if (data?.lastJob?.status === 'done') toast(t('settings.backup.done'))
    }
  }, [running]) // eslint-disable-line react-hooks/exhaustive-deps -- only on state changes

  const refresh = () => queryClient.invalidateQueries({ queryKey: documentKeys.backup })
  const create = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/backup')),
    onSuccess: () => refresh(),
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const verify = useMutation({
    mutationFn: (name: string) => unwrap(api.POST('/api/v1/backup/{name}/verify', { params: { path: { name } } })),
    onSuccess: (result) => toast(t('settings.backup.verified', { count: result?.files ?? 0 })),
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const remove = useMutation({
    mutationFn: (name: string) => unwrap(api.DELETE('/api/v1/backup/{name}', { params: { path: { name } } })),
    onSuccess: async () => {
      setDeleting(null)
      await refresh()
      toast(t('common:state.deleted'))
    },
  })

  return (
    <section aria-labelledby="doc-backup-title">
      <h3 id="doc-backup-title">{t('settings.backup.title')}</h3>
      <p className="small muted">{t('settings.backup.intro')}</p>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState compact error icon="alert" title={errorMessage(query.error, t)} />}
      {data && (
        <>
          <div className="row wrap">
            <Button variant="primary" icon="download" busy={create.isPending || running} onClick={() => create.mutate()}>
              {running ? t('settings.backup.running') : t('settings.backup.create')}
            </Button>
            {running && (
              <span className="small muted" role="status">
                {t('settings.backup.running')}
              </span>
            )}
          </div>
          {data.lastJob?.status === 'failed' && (
            <p className="note-strip">
              <span>{t('settings.backup.failed', { error: data.lastJob.error ?? '' })}</span>
            </p>
          )}
          <KeyValue items={[[t('settings.backup.folder'), <span className="doc-path">{data.folder ?? '–'}</span>]]} />
          <Table
            rows={backups}
            rowKey={(b) => b.name}
            caption={t('settings.backup.title')}
            empty={<p className="small muted">{t('settings.backup.empty')}</p>}
            columns={[
              { key: 'name', header: t('settings.backup.name'), render: (b) => <span className="mono">{b.name}</span> },
              { key: 'date', header: t('settings.backup.date'), render: (b) => formatDateTime(b.modifiedAt) },
              { key: 'size', header: t('settings.backup.size'), numeric: true, render: (b) => formatBytes(b.size) },
              {
                key: 'actions',
                header: <span className="sr-only">{t('common:actions.open')}</span>,
                render: (b) => (
                  <div className="row wrap">
                    <a className="btn small" href={`/api/v1/backup/${encodeURIComponent(b.name)}`} download>
                      {t('common:actions.download')}
                    </a>
                    <Button size="small" variant="ghost" busy={verify.isPending && verify.variables === b.name} onClick={() => verify.mutate(b.name)}>
                      {t('settings.backup.verify')}
                    </Button>
                    <Button size="small" variant="danger" icon="trash" onClick={() => setDeleting(b.name)}>
                      {t('common:actions.delete')}
                    </Button>
                  </div>
                ),
              },
            ]}
          />
          <AutoBackupForm overview={data} />
          <p className="tiny muted">{t('settings.backup.restoreHint')}</p>
        </>
      )}
      <Dialog
        open={deleting !== null}
        title={t('settings.backup.deleteTitle')}
        onClose={() => setDeleting(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => deleting && remove.mutate(deleting)}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t('settings.backup.deleteText', { name: deleting ?? '' })}</p>
        {remove.error && <p className="field-error">{errorMessage(remove.error, t)}</p>}
      </Dialog>
    </section>
  )
}

function AutoBackupForm({ overview }: { overview: Partial<BackupOverview> }) {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const [enabled, setEnabled] = useState(overview.auto?.enabled ?? false)
  const [hour, setHour] = useState(String(overview.auto?.hour ?? 2))
  const [keep, setKeep] = useState(String(overview.auto?.keep ?? 7))
  useEffect(() => {
    if (overview.auto) {
      setEnabled(overview.auto.enabled)
      setHour(String(overview.auto.hour))
      setKeep(String(overview.auto.keep))
    }
  }, [overview.auto?.enabled, overview.auto?.hour, overview.auto?.keep]) // eslint-disable-line react-hooks/exhaustive-deps
  const keepNumber = Number(keep)
  const valid = Number.isInteger(keepNumber) && keepNumber >= 1 && keepNumber <= 100
  const save = useMutation({
    mutationFn: () => unwrap(api.PUT('/api/v1/backup/auto', { body: { enabled, hour: Number(hour), keep: keepNumber } })),
    onSuccess: (result) => {
      queryClient.setQueryData(documentKeys.backup, result)
      toast(t('common:state.saved'))
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (valid) save.mutate()
  }
  return (
    <form className="stack" onSubmit={submit} aria-label={t('settings.backup.auto')}>
      <h4>{t('settings.backup.auto')}</h4>
      <Checkbox label={t('settings.backup.autoEnabled')} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
      <div className="doc-inline">
        <Field label={t('settings.backup.hour')}>
          <Select value={hour} onChange={(e) => setHour(e.target.value)} options={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: `${String(h).padStart(2, '0')}:00` }))} />
        </Field>
        <Field label={t('settings.backup.keep')}>
          <Input type="number" min={1} max={100} value={keep} onChange={(e) => setKeep(e.target.value)} />
        </Field>
        <Button type="submit" busy={save.isPending} disabled={!valid}>
          {t('common:actions.save')}
        </Button>
      </div>
      {overview.auto?.enabled && overview.nextAuto && (
        <p className="small muted">
          {t('settings.backup.nextAuto')}: {formatDateTime(overview.nextAuto)}
        </p>
      )}
      {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
    </form>
  )
}

export default function ExportBackupPanel() {
  return (
    <div className="doc-settings">
      <ExportSection />
      <BackupSection />
    </div>
  )
}
