/**
 * Vorsorge (docs/design.md "Liste + Detail"): status of the catalog rules for the active person, recorded
 * entries, capture form. Right sidebar: Details · Quelle · Notizen. Record only - no advice, no alarm colours.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson, type Person } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { formatDate } from '@/core/format'
import { Badge, Button, Checkbox, EmptyState, Icon, KeyValue, LoadingLine, PersonBadge, Table, useToast } from '@/core/ui'
import {
  checkupKeys,
  deleteEntry,
  getStatus,
  listEntries,
  listRules,
  type CheckupEntry,
  type CheckupRule,
  type RuleStatus,
} from './api'
import { EntryForm } from './EntryForm'
import { ageText, checkupError, dueText, entryLabel, formatPrecise, intervalText, localized, StateBadge } from './shared'
import './checkups.css'

type Selection = { kind: 'rule'; id: string } | { kind: 'entry'; id: string } | { kind: 'new'; ruleId: string | null } | null

function SourceLink({ rule, status }: { rule?: CheckupRule; status?: RuleStatus }) {
  const { t } = useTranslation('checkups')
  const url = rule?.sourceUrl ?? status?.sourceUrl
  const authority = rule?.authority ?? status?.authority ?? ''
  const review = rule?.needsReview ?? status?.needsReview ?? false
  const stop = (event: MouseEvent) => event.stopPropagation()
  return (
    <span className="chk-source">
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" onClick={stop}>
          {authority}
          <Icon name="external" />
        </a>
      ) : (
        authority
      )}
      {review && (
        <Badge tone="neutral" className="chk-review" title={t('source.needsReview')}>
          {t('source.badge')}
        </Badge>
      )}
    </span>
  )
}

function SourcePanel({ rule, entry, lang }: { rule: CheckupRule | null; entry: CheckupEntry | null; lang: string }) {
  const { t } = useTranslation('checkups')
  if (!rule) {
    return (
      <div className="stack">
        <p className="muted small">{entry ? t('source.free') : t('source.general')}</p>
        {entry?.documentId && <Link to={`/documents/${entry.documentId}`}>{t('details.openDocument')}</Link>}
      </div>
    )
  }
  const validity = rule.validUntil
    ? t('source.validRange', { from: formatDate(rule.validFrom), to: formatDate(rule.validUntil) })
    : rule.validFrom
      ? t('source.validFrom', { date: formatDate(rule.validFrom) })
      : '–'
  return (
    <div className="stack chk-source-panel">
      <h3>{localized(rule.names, lang)}</h3>
      {rule.needsReview && (
        <div className="note-strip warning">
          <Icon name="alert" />
          <p>{t('source.needsReview')}</p>
        </div>
      )}
      {rule.startUnknown && (
        <div className="note-strip info">
          <Icon name="info" />
          <p>{t('source.startUnknown')}</p>
        </div>
      )}
      <KeyValue
        items={[
          [t('source.authority'), rule.authority],
          [t('source.catalog'), rule.source],
          [t('source.validity'), validity],
          [t('details.interval'), intervalText(rule, t)],
          [t('details.age'), ageText(rule, t, lang)],
          [t('details.sex'), t(`sex.${rule.sex}`)],
        ]}
      />
      {rule.reviewBy && <p className="small muted">{t('source.reviewBy', { date: formatDate(rule.reviewBy) })}</p>}
      {rule.notes && <p className="small chk-notes-text">{localized(rule.notes, lang)}</p>}
      <a href={rule.sourceUrl} target="_blank" rel="noopener noreferrer" className="chk-source-link">
        <Icon name="external" /> {t('source.link')}
      </a>
      {entry?.documentId && <Link to={`/documents/${entry.documentId}`}>{t('details.openDocument')}</Link>}
    </div>
  )
}

function RuleDetails({
  status,
  rule,
  lang,
  onAdd,
  onOpenEntry,
}: {
  status: RuleStatus
  rule: CheckupRule | null
  lang: string
  onAdd: () => void
  onOpenEntry: (id: string) => void
}) {
  const { t } = useTranslation('checkups')
  const window =
    status.windowStart && status.windowEnd ? `${formatDate(status.windowStart)} – ${formatDate(status.windowEnd)}` : null
  return (
    <div className="stack">
      <h3>{localized(status.names, lang)}</h3>
      <div className="row">
        <StateBadge state={status.state} />
        <span className="small">{dueText(status, t)}</span>
      </div>
      <KeyValue
        items={[
          [t('details.reason'), t(`reasons.${status.reasonCode}`, { defaultValue: status.reasonCode })],
          [
            t('details.lastDone'),
            status.lastEntry ? (
              <button type="button" className="text-btn" onClick={() => onOpenEntry(status.lastEntry!.id)}>
                {formatPrecise(status.lastEntry.doneOn, status.lastEntry.precision)}
              </button>
            ) : (
              '–'
            ),
          ],
          [t('details.entries'), String(status.entryCount)],
          ...(rule ? ([[t('details.interval'), intervalText(rule, t)]] as Array<[string, string]>) : []),
          ...(window ? ([[rule?.window ? t('details.window') : t('details.age'), window]] as Array<[string, string]>) : []),
          ...(status.dueUntil ? ([[t('details.dueUntil'), formatDate(status.dueUntil)]] as Array<[string, string]>) : []),
        ]}
      />
      {status.reasonParams.tolerance_end && (
        <p className="small muted">
          {t('details.toleranceRange', {
            from: formatDate(status.reasonParams.tolerance_start),
            to: formatDate(status.reasonParams.tolerance_end),
          })}
        </p>
      )}
      <div>
        <Button icon="plus" onClick={onAdd}>
          {t('page.addForRule')}
        </Button>
      </div>
      <p className="muted tiny">{t('recordOnly')}</p>
    </div>
  )
}

function EntryDetails({
  entry,
  rules,
  person,
  lang,
  onEdit,
  onDeleted,
}: {
  entry: CheckupEntry
  rules: Map<string, CheckupRule>
  person: Person
  lang: string
  onEdit: () => void
  onDeleted: () => void
}) {
  const { t } = useTranslation('checkups')
  const queryClient = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)
  const remove = useMutation({
    mutationFn: () => deleteEntry(entry.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: checkupKeys.all })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      toast(t('form.deleted'))
      onDeleted()
    },
    onError: (error) => toast(checkupError(error, t), { tone: 'error' }),
  })
  const rule = entry.ruleId ? rules.get(entry.ruleId) : undefined
  return (
    <div className="stack">
      <h3>{entryLabel(entry, rules, lang)}</h3>
      <KeyValue
        items={[
          [t('details.rule'), rule ? localized(rule.names, lang) : t('details.free')],
          [t('details.title'), entry.title ?? '–'],
          [t('details.date'), formatPrecise(entry.doneOn, entry.precision)],
          [t('precision.label'), t(`precision.${entry.precision}`)],
          [t('details.provider'), entry.providerName ?? '–'],
          [
            t('details.document'),
            entry.documentId ? <Link to={`/documents/${entry.documentId}`}>{t('details.openDocument')}</Link> : '–',
          ],
          [t('details.notes'), entry.notes ?? '–'],
        ]}
      />
      {person.canWrite && (
        <div className="row">
          <Button icon="pencil" onClick={onEdit}>
            {t('common:actions.edit')}
          </Button>
          {confirming ? (
            <>
              <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
                {t('details.confirmDelete')}
              </Button>
              <Button variant="ghost" onClick={() => setConfirming(false)}>
                {t('common:actions.cancel')}
              </Button>
            </>
          ) : (
            <Button variant="danger" icon="trash" onClick={() => setConfirming(true)}>
              {t('common:actions.delete')}
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

export default function CheckupsPage() {
  const { t, i18n } = useTranslation('checkups')
  const lang = i18n.language
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [selection, setSelection] = useState<Selection>(null)
  const [editing, setEditing] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const [tab, setTab] = useState('details')

  const rules = useQuery({ queryKey: checkupKeys.rules, queryFn: listRules })
  const status = useQuery({
    queryKey: checkupKeys.status(personId ?? ''),
    queryFn: () => getStatus(personId!),
    enabled: personId !== null,
  })
  const entries = useQuery({
    queryKey: checkupKeys.entries(personId ?? ''),
    queryFn: () => listEntries(personId!),
    enabled: personId !== null,
  })

  // deep links: ?entry=<id> (timeline, search, entity url), ?new=1[&rule=<id>], ?rule=<id>
  const entryParam = params.get('entry')
  const ruleParam = params.get('rule')
  const newParam = params.get('new')
  useEffect(() => {
    if (entryParam) setSelection({ kind: 'entry', id: entryParam })
    else if (newParam) setSelection({ kind: 'new', ruleId: ruleParam })
    else if (ruleParam) setSelection({ kind: 'rule', id: ruleParam })
  }, [entryParam, ruleParam, newParam])

  // a person switch resets the selection (not on the first render: deep links must survive)
  const previousPerson = useRef(personId)
  useEffect(() => {
    if (previousPerson.current !== null && previousPerson.current !== personId) {
      setSelection((current) => (current?.kind === 'new' ? current : null))
      setEditing(false)
    }
    previousPerson.current = personId
  }, [personId])

  const ruleMap = useMemo(() => new Map((rules.data?.items ?? []).map((r) => [r.id, r])), [rules.data])
  const statusItems = useMemo(() => status.data?.items ?? [], [status.data])
  const entryItems = useMemo(() => entries.data?.items ?? [], [entries.data])
  // default view: applicable rules, but nothing that starts more than a year from now (adult screenings for a child)
  const defaultItems = useMemo(() => {
    const today = status.data?.today ?? ''
    const horizon = today ? `${Number(today.slice(0, 4)) + 1}${today.slice(4)}` : ''
    return statusItems.filter((s) => s.applicable && !(s.state === 'not_yet' && horizon && s.nextDue && s.nextDue > horizon))
  }, [statusItems, status.data?.today])
  const showEverything = showAll || status.data?.birthDateMissing === true
  const visible = showEverything ? statusItems : defaultItems
  const hiddenCount = statusItems.length - defaultItems.length

  const selectedEntry = selection?.kind === 'entry' ? (entryItems.find((e) => e.id === selection.id) ?? null) : null
  const selectedStatus = selection?.kind === 'rule' ? (statusItems.find((s) => s.ruleId === selection.id) ?? null) : null
  const sourceRule =
    selection?.kind === 'rule'
      ? (ruleMap.get(selection.id) ?? null)
      : selectedEntry?.ruleId
        ? (ruleMap.get(selectedEntry.ruleId) ?? null)
        : selection?.kind === 'new' && selection.ruleId
          ? (ruleMap.get(selection.ruleId) ?? null)
          : null
  const notesEntryId = selectedEntry?.id ?? selectedStatus?.lastEntry?.id ?? null

  const selectionLabel = selectedEntry
    ? entryLabel(selectedEntry, ruleMap, lang)
    : selectedStatus
      ? localized(selectedStatus.names, lang)
      : null
  useTheaContext({
    module: 'checkups',
    screen: selection?.kind === 'new' ? 'quick-entry' : selection ? 'detail' : 'list',
    personId,
    entities: entryItems.slice(0, 50).map((e) => ({ type: 'checkup_entry', id: e.id, label: entryLabel(e, ruleMap, lang) })),
    selection: selectedEntry ? { type: 'checkup_entry', id: selectedEntry.id, label: entryLabel(selectedEntry, ruleMap, lang) } : null,
    viewText: selectionLabel ? `${t('nav.title')} › ${selectionLabel}` : t('nav.title'),
  })

  const clearParams = () => {
    if (params.has('entry') || params.has('new') || params.has('rule')) setParams({}, { replace: true })
  }
  const select = (next: Selection) => {
    if (next) openContext()
    clearParams()
    setEditing(false)
    setSelection(next)
    setTab('details')
  }

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  let details
  if ((selection?.kind === 'new' || (selectedEntry && editing)) && rules.isPending) {
    details = <LoadingLine label={t('common:state.loading')} />
  } else if (selection?.kind === 'new' || (selectedEntry && editing)) {
    details = (
      <EntryForm
        key={selectedEntry && editing ? `edit-${selectedEntry.id}` : `new-${selection?.kind === 'new' ? selection.ruleId : ''}`}
        person={person}
        rules={rules.data?.items ?? []}
        entry={editing ? selectedEntry : null}
        presetRuleId={selection?.kind === 'new' ? selection.ruleId : null}
        onDone={(saved) => select({ kind: 'entry', id: saved.id })}
        onCancel={() => (editing ? setEditing(false) : select(null))}
      />
    )
  } else if (selectedEntry) {
    details = (
      <EntryDetails
        entry={selectedEntry}
        rules={ruleMap}
        person={person}
        lang={lang}
        onEdit={() => setEditing(true)}
        onDeleted={() => select(null)}
      />
    )
  } else if (selectedStatus) {
    details = (
      <RuleDetails
        status={selectedStatus}
        rule={ruleMap.get(selectedStatus.ruleId) ?? null}
        lang={lang}
        onAdd={() => select({ kind: 'new', ruleId: selectedStatus.ruleId })}
        onOpenEntry={(id) => select({ kind: 'entry', id })}
      />
    )
  } else {
    details = (
      <EmptyState
        compact
        icon="stethoscope"
        title={t('details.selectHint')}
        action={
          person.canWrite ? (
            <Button icon="plus" onClick={() => select({ kind: 'new', ruleId: null })}>
              {t('page.addEntry')}
            </Button>
          ) : undefined
        }
      />
    )
  }

  return (
    <Page
      title={t('nav.title')}
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          <Button variant="ghost" icon="calendar" onClick={() => navigate('/checkups/bonus')}>
            {t('page.bonusLink')}
          </Button>
          {person.canWrite && (
            <Button variant="primary" icon="plus" onClick={() => select({ kind: 'new', ruleId: null })}>
              {t('page.addEntry')}
            </Button>
          )}
        </>
      }
    >
      <div className="chk-page stack">
        {status.data?.birthDateMissing && (
          <div className="note-strip warning" role="note">
            <Icon name="alert" />
            <p>
              {t('birthDateMissing')} <Link to="/persons">{t('page.persons')}</Link>
            </p>
          </div>
        )}
        {status.data && !status.data.birthDateMissing && status.data.sexMissing && (
          <div className="note-strip info" role="note">
            <Icon name="info" />
            <p>{t('sexMissing')}</p>
          </div>
        )}

        <section className="chk-section" aria-labelledby="chk-status-title">
          <div className="toolbar chk-toolbar">
            <h2 id="chk-status-title">{t('page.statusTitle')}</h2>
            <span className="spacer" />
            {!status.data?.birthDateMissing && hiddenCount > 0 && (
              <Checkbox
                label={t('page.showAll', { count: hiddenCount })}
                checked={showAll}
                onChange={(e) => setShowAll(e.target.checked)}
              />
            )}
          </div>
          {status.isPending || rules.isPending ? (
            <LoadingLine label={t('common:state.loading')} />
          ) : status.error || rules.error ? (
            <EmptyState compact error icon="alert" title={checkupError(status.error ?? rules.error, t)} />
          ) : (
            <Table<RuleStatus>
              caption={t('page.statusTitle')}
              rows={visible}
              rowKey={(s) => s.ruleId}
              selectedKey={selection?.kind === 'rule' ? selection.id : null}
              onRowClick={(s) => select({ kind: 'rule', id: s.ruleId })}
              empty={<EmptyState compact icon="stethoscope" title={statusItems.length ? t('empty.status') : t('empty.catalog')} />}
              columns={[
                { key: 'name', header: t('columns.rule'), render: (s) => localized(s.names, lang) },
                {
                  key: 'last',
                  header: t('columns.last'),
                  render: (s) => (s.lastEntry ? formatPrecise(s.lastEntry.doneOn, s.lastEntry.precision) : '–'),
                },
                { key: 'next', header: t('columns.next'), render: (s) => dueText(s, t) },
                { key: 'state', header: t('columns.state'), render: (s) => <StateBadge state={s.state} /> },
                { key: 'source', header: t('columns.source'), render: (s) => <SourceLink status={s} /> },
              ]}
            />
          )}
        </section>

        <section className="chk-section" aria-labelledby="chk-entries-title">
          <div className="toolbar chk-toolbar">
            <h2 id="chk-entries-title">{t('page.entriesTitle')}</h2>
            <span className="muted small">{t('page.entryCount', { count: entries.data?.total ?? 0 })}</span>
          </div>
          {entries.isPending ? (
            <LoadingLine label={t('common:state.loading')} />
          ) : entries.isError ? (
            <EmptyState compact error icon="alert" title={checkupError(entries.error, t)} action={<Button onClick={() => entries.refetch()}>{t('common:actions.retry')}</Button>} />
          ) : (
            <Table<CheckupEntry>
              caption={t('page.entriesTitle')}
              rows={entryItems}
              rowKey={(e) => e.id}
              selectedKey={selection?.kind === 'entry' ? selection.id : null}
              onRowClick={(e) => select({ kind: 'entry', id: e.id })}
              empty={
                <EmptyState
                  compact
                  icon="note"
                  title={t('empty.entries')}
                  action={
                    person.canWrite ? (
                      <Button icon="plus" onClick={() => select({ kind: 'new', ruleId: null })}>
                        {t('page.addEntry')}
                      </Button>
                    ) : undefined
                  }
                />
              }
              columns={[
                { key: 'date', header: t('columns.date'), className: 'chk-nowrap', render: (e) => formatPrecise(e.doneOn, e.precision) },
                { key: 'label', header: t('columns.entry'), render: (e) => entryLabel(e, ruleMap, lang) },
                { key: 'provider', header: t('columns.provider'), render: (e) => e.providerName ?? '–' },
              ]}
            />
          )}
        </section>
        <p className="muted tiny">{t('recordOnly')}</p>
      </div>

      <ContextPanel
        initiallyOpen={false}
        selectionKey={selection ? selection.kind === 'new' ? `new:${selection.ruleId ?? ''}` : `${selection.kind}:${selection.id}` : null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', content: details },
          { id: 'source', content: <SourcePanel rule={sourceRule} entry={selectedEntry} lang={lang} /> },
          {
            id: 'notes',
            content: notesEntryId ? (
              <div className="stack">
                {!selectedEntry && <p className="muted small">{t('notes.lastEntry')}</p>}
                <NotesPanel key={notesEntryId} targetType="checkup_entry" targetId={notesEntryId} canWrite={person.canWrite ?? false} />
              </div>
            ) : (
              <p className="muted small">{t('notes.onlyEntries')}</p>
            ),
          },
        ]}
      />
    </Page>
  )
}
