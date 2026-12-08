/**
 * Settings › "Texterkennung & Eingang" (admins): OCR switch/languages (GET/PUT /api/v1/documents/settings)
 * and the watch folder `DATA_DIR/inbox/<person-slug>/` (GET/PUT /api/v1/documents/inbox, POST …/inbox/scan).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Badge, Button, Checkbox, EmptyState, Field, Input, KeyValue, LoadingLine, Select, Table, useToast } from '@/core/ui'
import { DOCUMENT_KINDS, documentKeys, type DocumentKind, type DocumentSettings, type InboxStatus } from './api'
import './documents.css'

function OcrSection() {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: documentKeys.settings,
    queryFn: () => unwrap(api.GET('/api/v1/documents/settings')),
  })
  const data = query.data as Partial<DocumentSettings> | undefined
  const [enabled, setEnabled] = useState(true)
  const [languages, setLanguages] = useState('deu+eng')
  useEffect(() => {
    if (typeof data?.ocrEnabled === 'boolean') setEnabled(data.ocrEnabled)
    if (typeof data?.ocrLanguages === 'string') setLanguages(data.ocrLanguages)
  }, [data?.ocrEnabled, data?.ocrLanguages])

  const save = useMutation({
    mutationFn: () => unwrap(api.PUT('/api/v1/documents/settings', { body: { ocrEnabled: enabled, ocrLanguages: languages.trim() } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: documentKeys.settings })
      toast(t('common:state.saved'))
    },
  })
  const valid = /^[a-z_]{3,8}(\+[a-z_]{3,8}){0,5}$/.test(languages.trim())
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (valid) save.mutate()
  }

  return (
    <section aria-labelledby="doc-ocr-title">
      <h3 id="doc-ocr-title">{t('settings.ocr.title')}</h3>
      <p className="small muted">{t('settings.ocr.intro')}</p>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState compact error icon="alert" title={errorMessage(query.error, t)} />}
      {data && (
        <>
          <div className="row wrap">
            {data.ocrAvailable ? <Badge tone="ok">{t('settings.ocr.available')}</Badge> : <Badge tone="info">{t('settings.ocr.missing')}</Badge>}
          </div>
          {data.ocrAvailable === false && (
            <p className="note-strip">
              <span>{t('settings.ocr.missingHint')}</span>
            </p>
          )}
          <form className="stack" onSubmit={submit}>
            <Checkbox label={t('settings.ocr.enabled')} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
            <div className="doc-inline">
              <Field label={t('settings.ocr.languages')} hint={t('settings.ocr.languagesHint')} error={valid ? undefined : t('settings.ocr.languagesHint')}>
                <Input value={languages} onChange={(e) => setLanguages(e.target.value)} />
              </Field>
              <Button type="submit" variant="primary" busy={save.isPending} disabled={!valid}>
                {t('common:actions.save')}
              </Button>
            </div>
            {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
          </form>
          {(data.textSources?.length ?? 0) > 0 && (
            <div className="doc-sources">
              <span className="small muted">{t('settings.ocr.sources')}:</span>
              {data.textSources?.map((source, index) => (
                <Badge key={source} tone="neutral">
                  {index + 1}. {t(`settings.ocr.source.${source}`, { defaultValue: source })}
                </Badge>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  )
}

function InboxSection() {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: documentKeys.inbox,
    queryFn: () => unwrap(api.GET('/api/v1/documents/inbox')),
    refetchInterval: (state) => ((state.state.data as Partial<InboxStatus> | undefined)?.enabled ? 15_000 : false),
  })
  const data = query.data as Partial<InboxStatus> | undefined
  const [enabled, setEnabled] = useState(false)
  const [interval, setIntervalValue] = useState('60')
  const [kind, setKind] = useState<DocumentKind>('other')
  useEffect(() => {
    if (typeof data?.enabled === 'boolean') setEnabled(data.enabled)
    if (typeof data?.interval === 'number') setIntervalValue(String(data.interval))
    if (data?.kind) setKind(data.kind)
  }, [data?.enabled, data?.interval, data?.kind])

  const seconds = Number(interval)
  const validInterval = Number.isInteger(seconds) && seconds >= 15 && seconds <= 86400
  const save = useMutation({
    mutationFn: () => unwrap(api.PUT('/api/v1/documents/inbox', { body: { enabled, interval: seconds, kind } })),
    onSuccess: async (result) => {
      queryClient.setQueryData(documentKeys.inbox, result)
      toast(t('common:state.saved'))
    },
  })
  const scan = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/documents/inbox/scan')),
    onSuccess: async (result) => {
      if (result?.busy) toast(t('settings.inbox.busy'), { tone: 'info' })
      else
        toast(
          t('settings.inbox.scanned', {
            imported: result?.imported ?? 0,
            duplicates: result?.duplicates ?? 0,
            unassigned: result?.unassigned ?? 0,
            failed: result?.failed ?? 0,
            waiting: result?.waiting ?? 0,
          }),
        )
      await queryClient.invalidateQueries({ queryKey: documentKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['timeline'] })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
    },
    onError: (error) => toast(errorMessage(error, t), { tone: 'error' }),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (validInterval) save.mutate()
  }
  const last = data?.lastRun ?? null
  const folders = Array.isArray(data?.folders) ? data.folders : []

  return (
    <section aria-labelledby="doc-inbox-title">
      <h3 id="doc-inbox-title">{t('settings.inbox.title')}</h3>
      <p className="small muted">{t('settings.inbox.intro')}</p>
      {query.isPending && <LoadingLine label={t('common:state.loading')} />}
      {query.error && <EmptyState compact error icon="alert" title={errorMessage(query.error, t)} />}
      {data && (
        <>
          <form className="stack" onSubmit={submit}>
            <Checkbox label={t('settings.inbox.enabled')} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
            <div className="doc-inline">
              <Field label={t('settings.inbox.interval')}>
                <Input type="number" min={15} max={86400} value={interval} onChange={(e) => setIntervalValue(e.target.value)} />
              </Field>
              <Field label={t('settings.inbox.kind')}>
                <Select value={kind} onChange={(e) => setKind(e.target.value as DocumentKind)} options={DOCUMENT_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))} />
              </Field>
              <Button type="submit" variant="primary" busy={save.isPending} disabled={!validInterval}>
                {t('common:actions.save')}
              </Button>
              <Button icon="refresh" busy={scan.isPending} onClick={() => scan.mutate()}>
                {t('settings.inbox.scan')}
              </Button>
            </div>
            {save.error && <p className="field-error">{errorMessage(save.error, t)}</p>}
          </form>
          <KeyValue
            items={[
              [t('settings.inbox.path'), <span className="doc-path">{data.path ?? '–'}</span>],
              [
                t('settings.inbox.lastRun'),
                last ? (
                  <span>
                    {formatDateTime(last.at)} ·{' '}
                    {t('settings.inbox.lastRunCounts', {
                      imported: last.imported,
                      duplicates: last.duplicates,
                      unassigned: last.unassigned,
                      failed: last.failed,
                    })}
                  </span>
                ) : (
                  t('settings.inbox.never')
                ),
              ],
              [t('settings.inbox.nextRun'), data.enabled && data.nextRun ? formatDateTime(data.nextRun) : t('settings.inbox.off')],
              [t('settings.inbox.unknown'), data.unknownFiles ?? 0],
              [t('settings.inbox.unassigned'), data.unassignedFiles ?? 0],
              [t('settings.inbox.failed'), data.failedFiles ?? 0],
            ]}
          />
          {folders.length > 0 && (
            <Table
              rows={folders}
              rowKey={(f) => f.personId}
              caption={t('settings.inbox.folders')}
              dense
              columns={[
                { key: 'name', header: t('fields.person'), render: (f) => f.name },
                { key: 'folder', header: t('settings.inbox.folder'), render: (f) => <span className="mono">inbox/{f.slug}/</span> },
                { key: 'files', header: t('settings.inbox.waiting'), numeric: true, render: (f) => f.files },
              ]}
            />
          )}
        </>
      )}
    </section>
  )
}

export default function DocumentSettingsPanel() {
  return (
    <div className="doc-settings">
      <OcrSection />
      <InboxSection />
    </div>
  )
}
