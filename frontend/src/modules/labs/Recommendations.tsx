import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { NoteEditor, notesKeys, type NoteRead } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Field, LoadingLine, Panel, PersonBadge, Select, useToast } from '@/core/ui'
import { labErrorMessage, type LabValue } from './api'
import { formatValueWithUnit } from './units'
import './recommendations.css'

const RECOMMENDATION_TAG = 'Laborempfehlung'

/** The matrix collapses a day to one cell. The values endpoint includes every measurement with its own ID. */
async function confirmedValues(personId: string, signal: AbortSignal) {
  const values: LabValue[] = []
  for (;;) {
    const page = await unwrap(api.GET('/api/v1/labs/values', {
      params: { query: { person_id: personId, verified: true, limit: 1000, offset: values.length } }, signal,
    }))
    values.push(...page.items)
    if (!page.items.length || values.length >= page.total) return values
  }
}

function collectionLabel(value: LabValue) {
  return [formatDate(value.collectedOn), formatValueWithUnit(value, value.decimals), value.labName].filter(Boolean).join(' · ')
}

const parameterKey = (value: LabValue) => value.code ?? `raw:${value.rawName || value.name}`

function Composer({ person, values, initialValue }: { person: Person; values: LabValue[]; initialValue?: LabValue }) {
  const { t, i18n } = useTranslation('labs')
  const notify = useToast()
  const [parameter, setParameter] = useState(initialValue ? parameterKey(initialValue) : '')
  const [valueId, setValueId] = useState(initialValue?.id ?? '')
  const groups = useMemo(() => {
    const grouped = new Map<string, LabValue[]>()
    for (const value of values) {
      const key = parameterKey(value)
      const group = grouped.get(key)
      if (group) group.push(value)
      else grouped.set(key, [value])
    }
    return grouped
  }, [values])
  const options = useMemo(() => Array.from(groups, ([value, [first]]) => ({ value, label: first.name }))
    .sort((a, b) => a.label.localeCompare(b.label, i18n.language)), [groups, i18n.language])
  const measurements = groups.get(parameter) ?? []
  const target = measurements.find((value) => value.id === valueId)
  return (
    <Panel title={t('recommendations.new')} actions={<PersonBadge name={person.displayName} color={person.color} />}>
      <div className="lab-recommendation-target">
        <Field label={t('matrix.parameter')}>
          <Select options={options} placeholder={t('recommendations.pickParameter')} value={parameter}
            onChange={(event) => {
              const next = event.target.value
              const group = groups.get(next)
              setParameter(next)
              setValueId(group?.length === 1 ? group[0].id : '')
            }}
          />
        </Field>
        <Field label={t('recommendations.measurement')}>
          <Select options={measurements.map((value) => ({ value: value.id, label: collectionLabel(value) }))}
            placeholder={t('recommendations.pickMeasurement')} value={target?.id ?? ''} disabled={!measurements.length}
            onChange={(event) => setValueId(event.target.value)} />
        </Field>
      </div>
      <NoteEditor targetType="observation" targetId={target?.id}
        textOnly={{ label: t('recommendations.text'), submitLabel: t('recommendations.save'), tags: [RECOMMENDATION_TAG] }}
        onSaved={() => notify(t('recommendations.saved'))} />
    </Panel>
  )
}

function RecommendationItem({ note, value, person }: { note: NoteRead; value?: LabValue; person: Person }) {
  const { t } = useTranslation('labs')
  // Keep the version the writer started from, even if a background refetch delivers a newer note.
  const [editing, setEditing] = useState<NoteRead | null>(null)
  const url = value?.code
    ? `/labs/${encodeURIComponent(value.code)}?observation=${encodeURIComponent(value.id)}`
    : value?.documentId ? `/documents/${encodeURIComponent(value.documentId)}?page=${value.pageNo || 1}` : null
  return (
    <li className="lab-recommendation">
      <div className="lab-recommendation-head">
        <div>
          {url ? <Link to={url}>{value?.name}</Link> : <strong>{value?.name ?? t('recommendations.missingTarget')}</strong>}
          {value && <div className="small muted num">{collectionLabel(value)}</div>}
        </div>
        {person.canWrite && !editing &&
          <Button size="small" variant="ghost" icon="pencil" onClick={() => setEditing(note)}>{t('common:actions.edit')}</Button>}
      </div>
      {editing && person.canWrite ? (
        <div className="stack">
          <PersonBadge name={person.displayName} color={person.color} />
          <NoteEditor note={editing} autoFocus
            textOnly={{ label: t('recommendations.text'), submitLabel: t('common:actions.save'), tags: [RECOMMENDATION_TAG] }}
            onSaved={() => setEditing(null)} onCancel={() => setEditing(null)} />
        </div>
      ) : <p className="notes-text">{note.text}</p>}
    </li>
  )
}

export default function Recommendations({ initialObservationId }: { initialObservationId?: string }) {
  const { t, i18n } = useTranslation('labs')
  const { person, personId } = useActivePerson()
  useTheaContext({ module: 'labs', screen: 'recommendations', personId, viewText: t('recommendations.viewText') })
  const values = useQuery({
    queryKey: ['labs', 'values', personId, 'verified', i18n.language],
    queryFn: ({ signal }) => confirmedValues(personId!, signal),
    enabled: Boolean(personId),
  })
  const byId = useMemo(() => new Map(values.data?.map((value) => [value.id, value])), [values.data])
  const notes = useInfiniteQuery({
    queryKey: notesKeys.page({ personId, targetType: 'observation', tag: RECOMMENDATION_TAG }),
    enabled: Boolean(personId),
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => unwrap(api.GET('/api/v1/notes', {
      params: { query: { person_id: personId!, target_type: 'observation', tag: RECOMMENDATION_TAG, order: 'newest', offset: pageParam, limit: 50 } },
      signal,
    })),
    getNextPageParam: (last, _pages, offset) => {
      const next = offset + last.items.length
      return last.items.length && next < last.total ? next : undefined
    },
  })
  if (!person) return null
  if (values.isPending || notes.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (values.isError) return <EmptyState error icon="alert" title={labErrorMessage(values.error, t)} />
  const initialValue = initialObservationId ? byId.get(initialObservationId) : undefined
  const items = (notes.data?.pages ?? []).flatMap((page) => page.items)
  return (
    <div className="lab-recommendations">
      {person.canWrite && values.data.length > 0 && <Composer key={person.id} person={person} values={values.data} initialValue={initialValue} />}
      {notes.error && <EmptyState error icon="note" title={t('notes:loadError')} text={errorMessage(notes.error, t)} />}
      {notes.isSuccess && items.length === 0 && (
        <EmptyState compact icon="note" title={t('recommendations.empty')} text={person.canWrite && !values.data.length ? t('recommendations.needsValue') : undefined}
          action={person.canWrite && !values.data.length ? <Link className="btn small" to="/labs/new">{t('matrix.emptyAction')}</Link> : undefined} />
      )}
      {items.length > 0 && (
        <section>
          <h3>{t('recommendations.list')}</h3>
          <ul className="lab-recommendation-list">
            {items.map((note) => <RecommendationItem key={note.id} note={note} value={byId.get(note.targetId)} person={person} />)}
          </ul>
          {notes.hasNextPage && <Button busy={notes.isFetchingNextPage} onClick={() => void notes.fetchNextPage()}>{t('notes:more')}</Button>}
        </section>
      )}
    </div>
  )
}
