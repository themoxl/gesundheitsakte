/** Episodes list (docs/design.md §3 "Liste + Detail"): table in the middle, create form in the right sidebar. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { formatDateTime, formatNumber } from '@/core/format'
import { useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, EmptyState, Field, Input, LoadingLine, PersonBadge, Table, Textarea } from '@/core/ui'
import { createEpisode, episodeError, episodeKeys, invalidateEpisodes, listEpisodes, type Episode } from './api'
import { fromLocalInput, toLocalInput } from './time'
import './episodes.css'

function CreateEpisodeForm({ personId }: { personId: string }) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [title, setTitle] = useState(() => t('defaults.feverTitle'))
  const [startedAt, setStartedAt] = useState(() => toLocalInput())
  const [notes, setNotes] = useState('')
  const mutation = useMutation({
    mutationFn: () => createEpisode({ personId, title: title.trim(), startedAt: fromLocalInput(startedAt), notes: notes || null }),
    onSuccess: async (episode) => {
      await invalidateEpisodes(queryClient)
      navigate(`/episodes/${episode.id}`)
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }
  return (
    <form onSubmit={submit} className="stack epi-form">
      <h4>{t('list.new')}</h4>
      <Field label={t('fields.title')}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
      </Field>
      <Field label={t('fields.startedAt')}>
        <Input type="datetime-local" value={startedAt} onChange={(e) => setStartedAt(e.target.value)} required />
      </Field>
      <Field label={t('fields.notes')}>
        <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} />
      </Field>
      {mutation.error && <p className="field-error">{episodeError(mutation.error, t)}</p>}
      <Button type="submit" variant="primary" busy={mutation.isPending}>
        {t('common:actions.create')}
      </Button>
    </form>
  )
}

export default function EpisodesPage() {
  const { t } = useTranslation('episodes')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const navigate = useNavigate()
  const personId = person?.id ?? null
  const episodes = useQuery({
    queryKey: episodeKeys.list(personId ?? ''),
    queryFn: () => listEpisodes(personId!),
    enabled: personId !== null,
  })
  const items = episodes.data?.items ?? []

  useTheaContext({
    module: 'episodes',
    screen: 'list',
    personId,
    entities: items.slice(0, 50).map((e) => ({ type: 'episode', id: e.id, label: e.title })),
    viewText: t('nav.title'),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  return (
    <Page title={t('list.title')} actions={
      <>
        <PersonBadge name={person.displayName} color={person.color} />
        {person.canWrite && <Button variant="primary" icon="plus" onClick={openContext}>{t('list.new')}</Button>}
      </>
    }>
      {episodes.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : episodes.isError ? (
        <EmptyState error icon="alert" title={t('list.loadError')} text={episodeError(episodes.error, t)} action={<Button onClick={() => episodes.refetch()}>{t('common:actions.retry')}</Button>} />
      ) : (
        <div className="stack">
          <Table<Episode>
            caption={t('list.title')}
            rows={items}
            rowKey={(e) => e.id}
            onRowClick={(e) => navigate(`/episodes/${e.id}`)}
            empty={<EmptyState compact icon="thermometer" title={t('list.empty')} action={person.canWrite ? <Button icon="plus" onClick={openContext}>{t('list.emptyAction')}</Button> : undefined} />}
            columns={[
              { key: 'title', header: t('fields.title'), render: (e) => <strong>{e.title}</strong> },
              { key: 'startedAt', header: t('fields.startedAt'), render: (e) => formatDateTime(e.startedAt) },
              {
                key: 'status',
                header: t('fields.status'),
                render: (e) =>
                  e.status === 'open' ? <Badge tone="accent">{t('list.open')}</Badge> : <span className="small">{formatDateTime(e.endedAt)}</span>,
              },
              { key: 'readings', header: t('fields.readings'), numeric: true, render: (e) => String(e.stats.readingCount) },
              {
                key: 'max',
                header: t('fields.max'),
                numeric: true,
                render: (e) => (e.stats.maxTemperature === null ? '–' : `${formatNumber(e.stats.maxTemperature, 1)} °C`),
              },
              {
                key: 'last',
                header: t('fields.lastAdministration'),
                render: (e) => formatDateTime(e.stats.lastAdministrationAt),
              },
            ]}
          />
        </div>
      )}
      <ContextPanel initiallyOpen={false} tabs={[{ id: 'details', content: person.canWrite ? <CreateEpisodeForm key={person.id} personId={person.id} /> : <p className="muted small">{t('list.empty')}</p> }]} />
    </Page>
  )
}
