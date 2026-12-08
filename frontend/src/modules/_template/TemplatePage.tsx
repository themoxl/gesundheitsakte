/**
 * List + detail page pattern (docs/design.md §3): table in the middle, details in the right sidebar,
 * Thea context published, person scoping via useActivePerson, i18n namespace = folder name.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatNumber, todayIso } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, DateInput, EmptyState, Field, Input, KeyValue, LoadingLine, PersonBadge, Table, useToast } from '@/core/ui'
import { createEntry, listEntries, templateKeys, type TemplateEntry } from './api'
import './template.css'

function EntryForm({ personId, onDone }: { personId: string; onDone: () => void }) {
  const { t } = useTranslation('template')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [title, setTitle] = useState('')
  const [entryDate, setEntryDate] = useState<string | null>(todayIso())
  const mutation = useMutation({
    mutationFn: () => createEntry({ personId, title, entryDate: entryDate ?? todayIso() }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: templateKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('common:state.saved'))
      setTitle('')
      onDone()
    },
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    mutation.mutate()
  }
  return (
    <form onSubmit={submit} className="tpl-form">
      <Field label={t('fields.title')}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} required />
      </Field>
      <Field label={t('fields.date')}>
        <DateInput value={entryDate} onValueChange={setEntryDate} required />
      </Field>
      {mutation.error && <p className="field-error">{errorMessage(mutation.error, t)}</p>}
      <Button type="submit" variant="primary" busy={mutation.isPending}>
        {t('common:actions.save')}
      </Button>
    </form>
  )
}

export default function TemplatePage() {
  const { t } = useTranslation('template')
  const { person } = useActivePerson()
  const { entryId } = useParams()
  const [selectedId, setSelectedId] = useState<string | null>(entryId ?? null)
  const personId = person?.id ?? null

  const entries = useQuery({
    queryKey: templateKeys.list(personId ?? ''),
    queryFn: () => listEntries(personId!),
    enabled: personId !== null,
  })
  const selected = entries.data?.items.find((e) => e.id === selectedId) ?? null

  // Mandatory for every module route (thea.md §8): identifiers and labels only, never values
  useTheaContext({
    module: 'template',
    screen: selected ? 'detail' : 'list',
    personId,
    entities: (entries.data?.items ?? []).map((e) => ({ type: 'template_entry', id: e.id, label: e.title })),
    selection: selected ? { type: 'template_entry', id: selected.id, label: selected.title } : null,
    viewText: t('nav.title'),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  return (
    <Page title={t('nav.title')} actions={<PersonBadge name={person.displayName} color={person.color} />}>
      {entries.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : (
        <Table<TemplateEntry>
          caption={t('nav.title')}
          rows={entries.data?.items ?? []}
          rowKey={(e) => e.id}
          selectedKey={selectedId}
          onRowClick={(e) => setSelectedId(e.id)}
          empty={<EmptyState compact icon="note" title={t('empty')} />}
          columns={[
            { key: 'title', header: t('fields.title') },
            { key: 'entryDate', header: t('fields.date'), render: (e) => formatDate(e.entryDate) },
            { key: 'value', header: t('fields.value'), numeric: true, render: (e) => formatNumber(e.value) },
          ]}
        />
      )}
      <ContextPanel
        openOnPhone={selected !== null}
        tabs={[
          {
            id: 'details',
            content: selected ? (
              <KeyValue
                items={[
                  [t('fields.title'), selected.title],
                  [t('fields.date'), formatDate(selected.entryDate)],
                  [t('fields.value'), formatNumber(selected.value)],
                ]}
              />
            ) : (
              <EntryForm personId={person.id} onDone={() => undefined} />
            ),
          },
          { id: 'notes', content: <p className="muted small">{t('notesHint')}</p> },
        ]}
      />
    </Page>
  )
}
