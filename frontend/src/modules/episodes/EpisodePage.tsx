/**
 * Episode detail (docs/design.md §3 "Krankheitsepisode / Fieberkurve"): fever curve with administration marks
 * and symptom rows in the middle, tables below; right sidebar: overview + administration log + notes.
 * "Letzte Gabe vor …" is a live fact – there is no next-dose time anywhere.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { formatDateTime, formatNumber } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import {
  Badge,
  Button,
  Dialog,
  EmptyState,
  Field,
  Input,
  KeyValue,
  LoadingLine,
  Panel,
  PersonBadge,
  Select,
  Table,
  Textarea,
  TextButton,
  useToast,
} from '@/core/ui'
import {
  administrationText,
  deleteAdministration,
  deleteEpisode,
  deleteSymptom,
  deleteTemperature,
  episodeError,
  episodeKeys,
  getEpisodeDetail,
  getSymptomCatalog,
  invalidateEpisodes,
  updateAdministration,
  updateEpisode,
  updateSymptom,
  type Administration,
  type Episode,
  type EpisodeDetail,
  type Reading,
  type Symptom,
} from './api'
import { FeverChart } from './FeverChart'
import { LastAdministration } from './LastAdministration'
import { AdministrationSheet, FeverSheet, SymptomSheet } from './QuickSheets'
import { formatDuration, fromLocalInput, toLocalInput, useNow } from './time'
import './episodes.css'

type Selection = { kind: 'reading' | 'symptom' | 'administration'; id: string } | null
type SheetKind = 'fever' | 'administration' | 'symptom' | null

function EpisodeStatusLine({ episode }: { episode: Episode }) {
  const { t } = useTranslation('episodes')
  const now = useNow()
  if (episode.status === 'open') {
    return <span>{t('detail.running', { duration: formatDuration(now - new Date(episode.startedAt).getTime(), t) })}</span>
  }
  return <span>{t('detail.range', { start: formatDateTime(episode.startedAt), end: formatDateTime(episode.endedAt) })}</span>
}

function EpisodeForm({ episode, canWrite }: { episode: Episode; canWrite: boolean }) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const toast = useToast()
  const navigate = useNavigate()
  const [title, setTitle] = useState(episode.title)
  const [startedAt, setStartedAt] = useState(toLocalInput(episode.startedAt))
  const [endedAt, setEndedAt] = useState(episode.endedAt ? toLocalInput(episode.endedAt) : '')
  const [notes, setNotes] = useState(episode.notes ?? '')
  const [confirm, setConfirm] = useState(false)
  const save = useMutation({
    mutationFn: () =>
      updateEpisode(episode.id, {
        title: title.trim(),
        startedAt: fromLocalInput(startedAt),
        endedAt: endedAt ? fromLocalInput(endedAt) : null,
        notes: notes || null,
      }),
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      toast(t('common:state.saved'))
    },
  })
  const remove = useMutation({
    mutationFn: () => deleteEpisode(episode.id),
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      toast(t('detail.deleted'))
      navigate('/episodes')
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  if (!canWrite) return null
  return (
    <form onSubmit={submit} className="stack epi-form">
      <h4>{t('detail.edit')}</h4>
      <Field label={t('fields.title')}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
      </Field>
      <Field label={t('fields.startedAt')}>
        <Input type="datetime-local" value={startedAt} onChange={(e) => setStartedAt(e.target.value)} required />
      </Field>
      <Field label={t('fields.endedAt')}>
        <Input type="datetime-local" value={endedAt} onChange={(e) => setEndedAt(e.target.value)} />
      </Field>
      <Field label={t('fields.notes')}>
        <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} />
      </Field>
      {(save.error || remove.error) && <p className="field-error">{episodeError(save.error ?? remove.error, t)}</p>}
      <div className="row">
        <Button type="submit" variant="primary" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <span className="spacer" />
        <Button variant="danger" icon="trash" onClick={() => setConfirm(true)}>
          {t('detail.delete')}
        </Button>
      </div>
      <Dialog
        open={confirm}
        title={t('detail.delete')}
        onClose={() => setConfirm(false)}
        footer={
          <>
            <Button onClick={() => setConfirm(false)}>{t('common:actions.cancel')}</Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t('detail.deleteConfirm')}</p>
      </Dialog>
    </form>
  )
}

function Overview({ detail, canWrite }: { detail: EpisodeDetail; canWrite: boolean }) {
  const { t } = useTranslation('episodes')
  const { episode, maxReading, administrations } = detail
  return (
    <div className="stack">
      <KeyValue
        items={[
          [t('fields.title'), episode.title],
          [t('fields.startedAt'), formatDateTime(episode.startedAt)],
          [t('fields.status'), <EpisodeStatusLine key="status" episode={episode} />],
          [t('fields.readings'), String(detail.readings.length)],
          [t('fields.max'), maxReading ? `${formatNumber(maxReading.value, 1)} °C · ${formatDateTime(maxReading.at)}` : '–'],
        ]}
      />
      <section>
        <h4>{t('detail.administrations')}</h4>
        <LastAdministration last={detail.lastAdministration} running={episode.status === 'open'} />
        {administrations.length === 0 ? (
          <p className="muted small">{t('detail.noAdministrations')}</p>
        ) : (
          <ul className="list-plain epi-log">
            {[...administrations].reverse().map((a) => (
              <li key={a.id}>
                <span className="grow">{administrationText(a)}</span>
                <span className="tiny muted">{formatDateTime(a.at)}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="tiny muted">{t('detail.recordOnly')}</p>
      </section>
      {episode.notes && <p className="small epi-notes">{episode.notes}</p>}
      <EpisodeForm key={episode.updatedAt} episode={episode} canWrite={canWrite} />
    </div>
  )
}

function ReadingDetails({ episode, reading, canWrite, onDone }: { episode: Episode; reading: Reading; canWrite: boolean; onDone: () => void }) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const remove = useMutation({
    mutationFn: () => deleteTemperature(episode.id, reading.id),
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      onDone()
    },
  })
  return (
    <div className="stack">
      <h4>{t('detail.selected')}</h4>
      <KeyValue
        items={[
          [t('fields.temperature'), `${formatNumber(reading.value, 1)} °C`],
          [t('fields.time'), formatDateTime(reading.at)],
          [t('fields.site'), reading.site ? t(`sites.${reading.site}`) : '–'],
          [t('fields.source'), reading.linked ? reading.source : t('detail.fromVitals')],
        ]}
      />
      {reading.note && <p className="small">{reading.note}</p>}
      {!reading.linked && <p className="tiny muted">{t('detail.notLinked')}</p>}
      {canWrite && reading.linked && (
        <Button variant="danger" icon="trash" busy={remove.isPending} onClick={() => remove.mutate()}>
          {t('detail.deleteReading')}
        </Button>
      )}
      {remove.error && <p className="field-error">{episodeError(remove.error, t)}</p>}
    </div>
  )
}

function SymptomEditor({ symptom, canWrite, onDone }: { symptom: Symptom; canWrite: boolean; onDone: () => void }) {
  const { t, i18n } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const catalog = useQuery({ queryKey: episodeKeys.catalog, queryFn: getSymptomCatalog, staleTime: Infinity })
  const [slug, setSlug] = useState(symptom.symptom)
  const [label, setLabel] = useState(symptom.label ?? '')
  const [intensity, setIntensity] = useState(symptom.intensity === null ? '' : String(symptom.intensity))
  const [at, setAt] = useState(toLocalInput(symptom.at))
  const [note, setNote] = useState(symptom.note ?? '')
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const save = useMutation({
    mutationFn: () =>
      updateSymptom(symptom.id, {
        symptom: slug,
        label: label.trim() || null,
        intensity: intensity === '' ? null : Number(intensity),
        at: fromLocalInput(at),
        note: note || null,
      }),
    onSuccess: () => invalidateEpisodes(queryClient),
  })
  const remove = useMutation({
    mutationFn: () => deleteSymptom(symptom.id),
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      onDone()
    },
  })
  if (!canWrite) {
    return (
      <KeyValue
        items={[
          [t('fields.symptom'), symptom.display],
          [t('fields.intensity'), symptom.intensity === null ? '–' : t('intensity.short', { value: symptom.intensity })],
          [t('fields.time'), formatDateTime(symptom.at)],
          [t('fields.note'), symptom.note],
        ]}
      />
    )
  }
  return (
    <form
      className="stack epi-form"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <h4>{t('detail.selected')}</h4>
      <Field label={t('fields.symptom')}>
        <Select
          value={slug}
          onChange={(e) => setSlug(e.target.value)}
          options={(Array.isArray(catalog.data) && catalog.data.length ? catalog.data : [{ id: symptom.symptom, names: { de: symptom.display, en: symptom.display } }]).map((c) => ({
            value: c.id,
            label: c.names[lang] ?? c.names.de ?? c.id,
          }))}
        />
      </Field>
      <Field label={t('fields.symptomLabel')}>
        <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={200} required={slug === 'other'} />
      </Field>
      <Field label={t('fields.intensity')}>
        <Select
          value={intensity}
          onChange={(e) => setIntensity(e.target.value)}
          placeholder="–"
          options={[0, 1, 2, 3].map((level) => ({ value: String(level), label: t(`intensity.${level}`) }))}
        />
      </Field>
      <Field label={t('fields.time')}>
        <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} required />
      </Field>
      <Field label={t('fields.note')}>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
      </Field>
      {(save.error || remove.error) && <p className="field-error">{episodeError(save.error ?? remove.error, t)}</p>}
      <div className="row">
        <Button type="submit" variant="primary" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <span className="spacer" />
        <Button variant="danger" icon="trash" busy={remove.isPending} onClick={() => remove.mutate()}>
          {t('detail.deleteEntry')}
        </Button>
      </div>
    </form>
  )
}

function AdministrationEditor({ item, canWrite, onDone }: { item: Administration; canWrite: boolean; onDone: () => void }) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const [label, setLabel] = useState(item.medicationLabel)
  const [dose, setDose] = useState(item.doseText ?? '')
  const [at, setAt] = useState(toLocalInput(item.at))
  const [note, setNote] = useState(item.note ?? '')
  const save = useMutation({
    mutationFn: () =>
      updateAdministration(item.id, { medicationLabel: label.trim(), doseText: dose === '' ? null : dose, at: fromLocalInput(at), note: note || null }),
    onSuccess: () => invalidateEpisodes(queryClient),
  })
  const remove = useMutation({
    mutationFn: () => deleteAdministration(item.id),
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      onDone()
    },
  })
  if (!canWrite) {
    return (
      <KeyValue
        items={[
          [t('fields.medication'), item.medicationLabel],
          [t('fields.dose'), item.doseText],
          [t('fields.time'), formatDateTime(item.at)],
          [t('fields.note'), item.note],
        ]}
      />
    )
  }
  return (
    <form
      className="stack epi-form"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <h4>{t('detail.selected')}</h4>
      <Field label={t('fields.medication')}>
        <Input value={label} onChange={(e) => setLabel(e.target.value)} required maxLength={200} />
      </Field>
      <Field label={t('fields.dose')}>
        <Input value={dose} onChange={(e) => setDose(e.target.value)} maxLength={200} />
      </Field>
      <Field label={t('fields.time')}>
        <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} required />
      </Field>
      <Field label={t('fields.note')}>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
      </Field>
      {item.refLabel && (
        <p className="small">
          {item.refUrl ? <Link to={item.refUrl}>{item.refLabel}</Link> : item.refLabel}
        </p>
      )}
      <p className="tiny muted">{t('detail.recordOnly')}</p>
      {(save.error || remove.error) && <p className="field-error">{episodeError(save.error ?? remove.error, t)}</p>}
      <div className="row">
        <Button type="submit" variant="primary" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
        <span className="spacer" />
        <Button variant="danger" icon="trash" busy={remove.isPending} onClick={() => remove.mutate()}>
          {t('detail.deleteEntry')}
        </Button>
      </div>
    </form>
  )
}

export default function EpisodePage() {
  const { t } = useTranslation('episodes')
  const { episodeId = '' } = useParams()
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [selection, setSelection] = useState<Selection>(null)
  const [sheet, setSheet] = useState<SheetKind>(null)
  const now = useNow()
  const detail = useQuery({ queryKey: episodeKeys.detail(episodeId), queryFn: () => getEpisodeDetail(episodeId), enabled: Boolean(episodeId) })
  const data = detail.data
  const episode = data?.episode ?? null
  const canWrite = person?.canWrite ?? false

  const selectedReading = selection?.kind === 'reading' ? data?.readings.find((r) => r.id === selection.id) : undefined
  const selectedSymptom = selection?.kind === 'symptom' ? data?.symptoms.find((s) => s.id === selection.id) : undefined
  const selectedAdministration = selection?.kind === 'administration' ? data?.administrations.find((a) => a.id === selection.id) : undefined

  useTheaContext({
    module: 'episodes',
    screen: 'detail',
    personId: person?.id ?? null,
    entities: episode ? [{ type: 'episode', id: episode.id, label: episode.title }] : [],
    selection: selectedReading
      ? { type: 'observation', id: selectedReading.id, label: formatDateTime(selectedReading.at) }
      : selectedSymptom
        ? { type: 'episode_symptom', id: selectedSymptom.id, label: selectedSymptom.display }
        : selectedAdministration
          ? { type: 'episode_administration', id: selectedAdministration.id, label: selectedAdministration.medicationLabel }
          : null,
    viewText: episode ? `${t('nav.title')} › ${episode.title}` : t('nav.title'),
  })

  const toggleOpen = useMutation({
    mutationFn: () => updateEpisode(episodeId, { endedAt: episode?.status === 'open' ? new Date().toISOString() : null }),
    onSuccess: async (updated) => {
      await invalidateEpisodes(queryClient)
      if (updated.status === 'closed') toast(t('detail.closed'))
    },
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  if (detail.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (!data || !episode) return <EmptyState icon="thermometer" title={t('common:errors.not_found')} error />

  const sheetProps = { personId: episode.personId, episodeId: episode.id, onClose: () => setSheet(null) }
  const clearSelection = () => setSelection(null)
  const selectEntry = (kind: NonNullable<Selection>['kind'], id: string) => {
    setSelection({ kind, id })
    openContext()
  }
  const entryNotes = selectedReading
    ? { type: 'observation', id: selectedReading.id, label: `${t('fields.temperature')} · ${formatDateTime(selectedReading.at)}` }
    : selectedSymptom
      ? { type: 'episode_symptom', id: selectedSymptom.id, label: `${selectedSymptom.display} · ${formatDateTime(selectedSymptom.at)}` }
      : selectedAdministration
        ? { type: 'episode_administration', id: selectedAdministration.id, label: `${selectedAdministration.medicationLabel} · ${formatDateTime(selectedAdministration.at)}` }
        : null
  const noteCanWrite = canWrite && person.id === episode.personId

  return (
    <Page
      title={episode.title}
      breadcrumb={<Link to="/episodes">{t('nav.title')}</Link>}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <Badge tone={episode.status === 'open' ? 'accent' : 'neutral'}>{t(`list.${episode.status}`)}</Badge>
          {canWrite && (
            <Button size="small" variant="ghost" busy={toggleOpen.isPending} onClick={() => toggleOpen.mutate()}>
              {episode.status === 'open' ? t('detail.close') : t('detail.reopen')}
            </Button>
          )}
        </>
      }
    >
      <div className="stack epi-detail">
        {/* compact head: the entry buttons live here, so the title in the page head keeps its room */}
        <div className="epi-toolbar">
          <p className="small epi-status">
            <EpisodeStatusLine episode={episode} />
          </p>
          {canWrite && (
            <div className="epi-toolbar-actions">
              <Button size="small" icon="thermometer" onClick={() => setSheet('fever')}>
                {t('fields.temperature')}
              </Button>
              <Button size="small" icon="pill" onClick={() => setSheet('administration')}>
                {t('chart.administration')}
              </Button>
              <Button size="small" icon="note" onClick={() => setSheet('symptom')}>
                {t('fields.symptom')}
              </Button>
            </div>
          )}
        </div>
        <LastAdministration last={data.lastAdministration} running={episode.status === 'open'} />
        <Panel title={t('detail.chart')}>
          {data.readings.length === 0 && data.symptoms.length === 0 && data.administrations.length === 0 ? (
            <p className="muted small">{t('detail.chartEmpty')}</p>
          ) : (
            <div data-testid="epi-fever-chart">
              <FeverChart
                startedAt={episode.startedAt}
                endedAt={episode.endedAt}
                readings={data.readings}
                administrations={data.administrations}
                symptoms={data.symptoms}
                now={now}
                onSelect={selectEntry}
              />
            </div>
          )}
        </Panel>
        <div className="epi-tables">
          <Panel title={t('detail.readings')}>
            <Table<Reading>
              caption={t('detail.readings')}
              dense
              rows={[...data.readings].reverse()}
              rowKey={(r) => r.id}
              selectedKey={selection?.kind === 'reading' ? selection.id : null}
              onRowClick={(r) => selectEntry('reading', r.id)}
              empty={<p className="muted small">{t('detail.noReadings')}</p>}
              columns={[
                { key: 'at', header: t('fields.time'), render: (r) => formatDateTime(r.at) },
                { key: 'value', header: '°C', numeric: true, render: (r) => formatNumber(r.value, 1) },
                {
                  key: 'site',
                  header: t('fields.site'),
                  render: (r) => (r.site ? t(`sites.${r.site}`) : r.linked ? '–' : <span className="muted">{t('detail.fromVitals')}</span>),
                },
              ]}
            />
          </Panel>
          <Panel title={t('detail.symptoms')}>
            <Table<Symptom>
              caption={t('detail.symptoms')}
              dense
              rows={[...data.symptoms].reverse()}
              rowKey={(s) => s.id}
              selectedKey={selection?.kind === 'symptom' ? selection.id : null}
              onRowClick={(s) => selectEntry('symptom', s.id)}
              empty={<p className="muted small">{t('detail.noSymptoms')}</p>}
              columns={[
                { key: 'at', header: t('fields.time'), render: (s) => formatDateTime(s.at) },
                { key: 'display', header: t('fields.symptom') },
                {
                  key: 'intensity',
                  header: t('fields.intensity'),
                  numeric: true,
                  render: (s) => (s.intensity === null ? '–' : t('intensity.short', { value: s.intensity })),
                },
              ]}
            />
          </Panel>
          <Panel title={t('detail.administrations')}>
            <Table<Administration>
              caption={t('detail.administrations')}
              dense
              rows={[...data.administrations].reverse()}
              rowKey={(a) => a.id}
              selectedKey={selection?.kind === 'administration' ? selection.id : null}
              onRowClick={(a) => selectEntry('administration', a.id)}
              empty={<p className="muted small">{t('detail.noAdministrations')}</p>}
              columns={[
                { key: 'at', header: t('fields.time'), render: (a) => formatDateTime(a.at) },
                { key: 'medicationLabel', header: t('fields.medication') },
                { key: 'doseText', header: t('fields.dose'), render: (a) => a.doseText ?? '–' },
              ]}
            />
            <p className="tiny muted">{t('detail.recordOnly')}</p>
          </Panel>
        </div>
      </div>
      <ContextPanel
        selectionKey={selection ? `${selection.kind}:${selection.id}` : null}
        tabs={[
          {
            id: 'details',
            content:
              selectedReading || selectedSymptom || selectedAdministration ? (
                <div className="stack">
                  <TextButton onClick={clearSelection}>‹ {t('detail.facts')}</TextButton>
                  {selectedReading && (
                    <ReadingDetails key={selectedReading.id} episode={episode} reading={selectedReading} canWrite={canWrite} onDone={clearSelection} />
                  )}
                  {selectedSymptom && <SymptomEditor key={selectedSymptom.id} symptom={selectedSymptom} canWrite={canWrite} onDone={clearSelection} />}
                  {selectedAdministration && (
                    <AdministrationEditor key={selectedAdministration.id} item={selectedAdministration} canWrite={canWrite} onDone={clearSelection} />
                  )}
                </div>
              ) : (
                <Overview detail={data} canWrite={canWrite} />
              ),
          },
          {
            id: 'notes',
            content: entryNotes ? (
              <div className="stack">
                <h4>{entryNotes.label}</h4>
                <NotesPanel key={`${entryNotes.type}:${entryNotes.id}`} targetType={entryNotes.type} targetId={entryNotes.id} canWrite={noteCanWrite} />
              </div>
            ) : <NotesPanel key={episode.id} targetType="episode" targetId={episode.id} canWrite={noteCanWrite} />,
          },
          ...(entryNotes ? [{ id: 'episode-notes', label: t('detail.episodeNotes'), content: <NotesPanel key={episode.id} targetType="episode" targetId={episode.id} canWrite={noteCanWrite} /> }] : []),
        ]}
      />
      {sheet === 'fever' && <FeverSheet {...sheetProps} />}
      {sheet === 'administration' && <AdministrationSheet {...sheetProps} />}
      {sheet === 'symptom' && <SymptomSheet {...sheetProps} />}
    </Page>
  )
}
