/**
 * Hearing page of an examination: the photo of the printout and the values side by side (stacked on a phone with
 * a "Foto | Werte" switch that keeps both mounted, so the editor's state and the zoom survive switching).
 * Right side: the charts when values exist, the editor when entering values, the suggestion read from a photo when
 * one waits. Unsaved manual changes are never replaced by a suggestion without asking.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext, useTheaReader } from '@/core/thea'
import { Button, Dialog, EmptyState, Icon, LoadingLine, PersonBadge, useToast } from '@/core/ui'
import { getProcedure, procedureKeys, type Procedure } from '../api'
import { getHearing, hearingKey, saveHearing } from './api'
import { HearingCharts } from './HearingCharts'
import { HearingEditor } from './HearingEditor'
import { HearingPhotos } from './HearingPhotos'
import { HearingSuggestion } from './HearingSuggestion'
import type { HearingMeasurements } from './types'
import { useHearingReading } from './useHearingReading'
import { cellsFromMeasurements, measurementCount } from './values'
import './hearing-page.css'

type View = 'photo' | 'values'

export default function HearingPage() {
  const { t } = useTranslation('procedures')
  const { procedureId = '' } = useParams()
  const query = useQuery({ queryKey: procedureKeys.detail(procedureId), queryFn: () => getProcedure(procedureId) })

  if (query.data) return <HearingView key={procedureId} procedure={query.data} />
  return (
    <Page title={t('hearing.open')} breadcrumb={<Link to="/procedures">{t('nav.title')}</Link>}>
      {query.isPending
        ? <LoadingLine label={t('common:state.loading')} />
        : <EmptyState error icon="alert" title={t('hearing.loadExaminationError')} text={errorMessage(query.error, t)} />}
    </Page>
  )
}

function HearingView({ procedure }: { procedure: Procedure }) {
  const { t } = useTranslation('procedures')
  const { persons } = useActivePerson()
  const person = persons.find((entry) => entry.id === procedure.personId)
  const canWrite = person?.canWrite ?? false
  const [params, setParams] = useSearchParams()
  const editing = canWrite && params.get('edit') === '1'
  const toast = useToast()
  const cache = useQueryClient()
  const key = hearingKey(procedure.id)
  const measurements = useQuery({ queryKey: key, queryFn: () => getHearing(procedure.id) })
  const data = measurements.data
  const hasMeasurements = measurementCount(data) > 0
  const reading = useHearingReading(procedure, canWrite)
  const [selectedId, setSelectedId] = useState<string>()
  const [view, setView] = useState<View>(() => (procedure.reports.length > 0 && params.get('edit') !== '1' ? 'photo' : 'values'))
  const [manualDirty, setManualDirty] = useState(false)
  const [askDiscard, setAskDiscard] = useState(false)
  const valuesHeading = useRef<HTMLHeadingElement>(null)

  useTheaContext({
    module: 'procedures',
    screen: 'hearing',
    personId: procedure.personId,
    entities: [{ type: 'procedure', id: procedure.id, label: procedure.title }],
    selection: { type: 'procedure', id: procedure.id, label: procedure.title },
    viewText: `${t('nav.title')} › ${procedure.title} › ${t('hearing.open')}`,
  })

  const setEditing = useCallback((open: boolean) => {
    setParams((previous) => {
      const next = new URLSearchParams(previous)
      if (open) next.set('edit', '1')
      else next.delete('edit')
      return next
    }, { replace: true })
  }, [setParams])

  const suggestion = canWrite ? reading.suggestions[0] : undefined
  const blocked = Boolean(suggestion) && editing && manualDirty
  const showSuggestion = Boolean(suggestion) && !blocked
  const photoNumber = (documentId: string | null) => {
    const index = procedure.reports.findIndex((report) => report.id === documentId)
    return index < 0 ? null : index + 1
  }

  // Asked to read the values, Thea starts the reading of the photo shown here (the review stays on this page).
  const shownPhoto = procedure.reports.find((report) => report.id === selectedId) ?? procedure.reports[0]
  useTheaReader(
    { type: 'procedure', id: procedure.id },
    canWrite && shownPhoto && reading.aiReady !== false
      ? {
          label: t('hearing.photos.number', { n: photoNumber(shownPhoto.id) ?? 1 }),
          start: () => {
            setView('photo')
            return reading.readAsync(shownPhoto.id)
          },
        }
      : null,
  )
  // `?lesen=1` (Thea opened the page to read): start reading the photo shown, once.
  const wantsReading = params.get('lesen') === '1'
  const readOnArrival = useRef(false)
  useEffect(() => {
    if (!wantsReading || readOnArrival.current || !canWrite || !shownPhoto || reading.aiReady === undefined) return
    readOnArrival.current = true
    setParams((previous) => {
      const next = new URLSearchParams(previous)
      next.delete('lesen')
      return next
    }, { replace: true })
    if (reading.aiReady === false) return
    setView('photo')
    reading.read(shownPhoto.id)
  }, [wantsReading, canWrite, shownPhoto, reading, setParams])

  // A suggestion takes the place of an unchanged manual editor, and the photo it came from is shown beside it.
  const shownSuggestion = showSuggestion ? suggestion?.id : undefined
  useEffect(() => {
    if (!shownSuggestion || !suggestion) return
    if (editing) setEditing(false)
    if (suggestion.documentId && procedure.reports.some((report) => report.id === suggestion.documentId)) setSelectedId(suggestion.documentId)
  }, [shownSuggestion]) // only when another suggestion is shown

  const save = useMutation({
    mutationFn: (values: HearingMeasurements) => saveHearing(procedure.id, values),
    onSuccess: async (values) => {
      await cache.cancelQueries({ queryKey: key })
      cache.setQueryData(key, values)
      void cache.invalidateQueries({ queryKey: procedureKeys.all })
      void cache.invalidateQueries({ queryKey: ['thea'] })
      setManualDirty(false)
      setEditing(false)
      toast(t('common:state.saved'))
    },
  })
  const openEditor = () => {
    save.reset()
    setEditing(true)
  }
  const showValues = () => {
    setView('values')
    window.setTimeout(() => valuesHeading.current?.focus(), 0)
  }

  const reportsCount = procedure.reports.length
  const readingNow = reading.reading
  let values
  if (measurements.isPending) {
    values = <LoadingLine label={t('common:state.loading')} />
  } else if (measurements.isError && !data) {
    values = <EmptyState error icon="alert" title={t('hearing.loadError')} text={errorMessage(measurements.error, t)} />
  } else if (showSuggestion && suggestion) {
    values = (
      <HearingSuggestion
        key={suggestion.id}
        capture={suggestion}
        procedure={procedure}
        photoNumber={photoNumber(suggestion.documentId)}
        hasStored={hasMeasurements}
        waiting={reading.suggestions.length - 1}
      />
    )
  } else if (editing && data) {
    values = (
      <>
        {blocked && suggestion && (
          <div className="note-strip ki proc-hearing-waiting" role="status">
            <Icon name="sparkle" />
            <span className="small">{t('hearing.suggestion.waiting', { n: photoNumber(suggestion.documentId) ?? 1 })}</span>
            <Button size="small" variant="ghost" onClick={() => setAskDiscard(true)}>{t('hearing.suggestion.show')}</Button>
          </div>
        )}
        <HearingEditor
          label={t('hearing.editor.title')}
          initial={cellsFromMeasurements(data)}
          busy={save.isPending}
          error={save.error ? errorMessage(save.error, t) : undefined}
          submitLabel={t('common:actions.save')}
          onSubmit={(next) => save.mutate(next)}
          onDirtyChange={setManualDirty}
          secondary={
            <Button variant="ghost" onClick={() => { save.reset(); setEditing(false) }} disabled={save.isPending}>
              {t('common:actions.cancel')}
            </Button>
          }
        />
      </>
    )
  } else if (data && hasMeasurements) {
    values = <HearingCharts data={data} />
  } else if (data) {
    values = (
      <EmptyState
        icon="activity"
        title={t('hearing.empty')}
        text={readingNow
          ? t('hearing.emptyReading')
          : canWrite
            ? reportsCount > 0 && reading.aiReady !== false ? t('hearing.emptyWithPhoto') : t('hearing.emptyWithoutPhoto')
            : undefined}
        action={canWrite ? <Button icon="pencil" onClick={openEditor}>{t('hearing.enter')}</Button> : undefined}
      />
    )
  }

  const valuesTitle = showSuggestion ? t('hearing.suggestion.title') : editing ? t('hearing.editor.title') : t('hearing.values')
  return (
    <Page
      title={t('hearing.open')}
      breadcrumb={<Link to={`/procedures/${procedure.id}`}>{t('nav.title')}</Link>}
      actions={person ? <PersonBadge name={person.displayName} color={person.color} /> : undefined}
    >
      {reading.dialog}
      <div className="proc-hearing">
        <div className="row wrap proc-hearing-head">
          <strong>{procedure.title}</strong>
          <span className="muted small">{formatDate(procedure.performedOn)}</span>
          {procedure.providerName || procedure.providerText ? <span className="muted small">· {procedure.providerName ?? procedure.providerText}</span> : null}
        </div>
        <div className="seg proc-hearing-switch" role="group" aria-label={t('hearing.view.label')}>
          <button type="button" aria-pressed={view === 'photo'} onClick={() => setView('photo')}>
            {t('hearing.view.photo')}
            {readingNow && <span className="spinner" aria-hidden="true" />}
          </button>
          <button type="button" aria-pressed={view === 'values'} onClick={() => setView('values')}>
            {t('hearing.view.values')}
            {suggestion && view !== 'values' && <span className="badge ki">{t('hearing.read.readyBadge')}</span>}
          </button>
        </div>
        <div className="proc-hearing-workspace" data-view={view}>
          <section className="proc-hearing-pane proc-hearing-photo-pane" aria-label={t('hearing.view.photo')}>
            <HearingPhotos
              procedure={procedure}
              canWrite={canWrite}
              selectedId={selectedId}
              onSelect={setSelectedId}
              reading={reading}
              readIsPrimary={!hasMeasurements && !suggestion && !editing}
              onShowValues={showValues}
            />
          </section>
          <section className="proc-hearing-pane proc-hearing-values-pane" aria-labelledby="proc-hearing-values-title">
            <div className="row wrap proc-hearing-values-head">
              <h2 id="proc-hearing-values-title" ref={valuesHeading} tabIndex={-1}>{valuesTitle}</h2>
              <span className="spacer" />
              {canWrite && !editing && !showSuggestion && hasMeasurements && (
                <Button size="small" icon="pencil" onClick={openEditor}>{t('hearing.edit')}</Button>
              )}
            </div>
            {values}
          </section>
        </div>
      </div>
      <Dialog
        open={askDiscard}
        title={t('hearing.suggestion.dirtyTitle')}
        onClose={() => setAskDiscard(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setAskDiscard(false)}>{t('hearing.suggestion.keepEditing')}</Button>
            <Button
              variant="primary"
              onClick={() => {
                setAskDiscard(false)
                setManualDirty(false)
                setEditing(false)
              }}
            >
              {t('hearing.suggestion.dirtyConfirm')}
            </Button>
          </>
        }
      >
        <p>{t('hearing.suggestion.dirtyText')}</p>
      </Dialog>
    </Page>
  )
}
