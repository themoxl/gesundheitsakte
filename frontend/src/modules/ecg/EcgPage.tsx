import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatNumber } from '@/core/format'
import { AreaNavButton, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Checkbox, Dialog, EmptyState, Icon, Input, LoadingLine, Panel, PersonBadge, Select, Table, Tabs, useToast } from '@/core/ui'
import { deleteExam, ecgKeys, KINDS, listExams, METRICS, type EcgExam, type EcgKind } from './api'
import { EcgForm } from './EcgForm'
import { EcgStudio } from './EcgStudio'
import { ReportTab } from './ReportTab'
import { importSmartwatchExam } from './studio'
import './ecg.css'

const metricValue = (value: number | null | undefined, unit: string) => value == null ? '—' : `${formatNumber(value)} ${unit}`

function ExamDetails({ exam, canWrite, onEdit, onDelete }: { exam: EcgExam; canWrite: boolean; onEdit: () => void; onDelete: () => void }) {
  const { t } = useTranslation('ecg')
  return <section className="stack ecg-detail" data-thea-ref={`ecg_exam:${exam.id}`} aria-label={exam.title}>
    <div className="row wrap ecg-detail-head">
      <h2>{formatDate(exam.performedOn)} · {exam.title}</h2>
      <Badge tone="neutral">{t(`kind.${exam.kind}`)}</Badge>
      {exam.recordedBy && <span className="muted small">{exam.recordedBy}</span>}
      <span className="spacer" />
      {canWrite && <div className="row wrap"><Button size="small" icon="pencil" onClick={onEdit}>{t('common:actions.edit')}</Button><Button size="small" variant="danger" icon="trash" onClick={onDelete}>{t('common:actions.delete')}</Button></div>}
    </div>
    <EcgStudio key={exam.id} exam={exam} canWrite={canWrite} report={(onOpenOriginal, onOpenContext) => <ReportTab exam={exam} canWrite={canWrite} onOpenOriginal={onOpenOriginal} onOpenContext={onOpenContext} />} />
  </section>
}

function Compare({ exams }: { exams: EcgExam[] }) {
  const { t } = useTranslation('ecg')
  const [picked, setPicked] = useState<string[] | null>(null)
  const ids = picked ?? exams.slice(0, 4).map((exam) => exam.id)
  const compared = exams.filter((exam) => ids.includes(exam.id))
  const toggle = (id: string) => setPicked(ids.includes(id) ? ids.filter((entry) => entry !== id) : [...ids, id])
  return <div className="stack">
    <Panel title={t('compare.pick')}>
      <div className="ecg-compare-pick">
        {exams.map((exam) => <Checkbox key={exam.id} label={`${formatDate(exam.performedOn)} · ${exam.title}`} checked={ids.includes(exam.id)} disabled={!ids.includes(exam.id) && compared.length >= 8} onChange={() => toggle(exam.id)} />)}
      </div>
      <p className="muted small">{t('compare.limit')}</p>
    </Panel>
    {compared.length === 0 ? <EmptyState compact icon="activity" title={t('compare.none')} /> : <>
      <div className="table-wrap ecg-compare-table"><table className="table dense sticky-first">
        <caption className="sr-only">{t('compare.title')}</caption>
        <thead><tr><th scope="col">{t('measurements')}</th>{compared.map((exam) => <th scope="col" key={exam.id}>{formatDate(exam.performedOn)}<br /><span className="muted small">{exam.title}</span></th>)}</tr></thead>
        <tbody>
          <tr><th scope="row">{t('fields.kind')}</th>{compared.map((exam) => <td key={exam.id}>{t(`kind.${exam.kind}`)}</td>)}</tr>
          {METRICS.map(({ key, unit }) => <tr key={key}><th scope="row">{t(`fields.${key}`)} <span className="muted">{unit}</span></th>{compared.map((exam) => <td className="num" key={exam.id}>{exam[key] == null ? '—' : formatNumber(exam[key])}</td>)}</tr>)}
          <tr><th scope="row">{t('fields.qtcMethod')}</th>{compared.map((exam) => <td key={exam.id}>{exam.qtcMethod || '—'}</td>)}</tr>
          <tr><th scope="row">{t('fields.rhythmText')}</th>{compared.map((exam) => <td key={exam.id}>{exam.rhythmText || '—'}</td>)}</tr>
        </tbody>
      </table></div>
      <p className="muted small">{t('compare.hint')}</p>
    </>}
  </div>
}

function PersonEcgPage({ personId, personName, personColor, canWrite }: { personId: string; personName: string; personColor?: string | null; canWrite: boolean }) {
  const { t } = useTranslation('ecg')
  const navigate = useNavigate()
  const { examId } = useParams()
  const client = useQueryClient()
  const toast = useToast()
  const [tab, setTab] = useState('archive')
  const [archiveExpanded, setArchiveExpanded] = useState(true)
  const [kind, setKind] = useState<EcgKind | 'all'>('all')
  const [search, setSearch] = useState('')
  const [form, setForm] = useState<'new' | 'edit' | null>(null)
  const [deleteId, setDeleteId] = useState<string | null>(null)
  const query = useQuery({ queryKey: ecgKeys.list(personId), queryFn: () => listExams(personId) })
  const exams = query.data?.items ?? []
  const needle = search.toLocaleLowerCase().trim()
  const filtered = exams.filter((exam) => (kind === 'all' || exam.kind === kind) && (!needle || [exam.title, exam.recordedBy, exam.findings, exam.rhythmText].some((value) => value?.toLocaleLowerCase().includes(needle))))
  const selected = filtered.find((exam) => exam.id === examId) ?? filtered[0] ?? null
  useTheaContext({ module: 'ecg', screen: tab === 'compare' ? 'compare' : selected ? 'detail' : 'list', personId,
    entities: filtered.slice(0, 30).map((exam) => ({ type: 'ecg_exam', id: exam.id, label: exam.title })),
    selection: selected && tab === 'archive' ? { type: 'ecg_exam', id: selected.id, label: selected.title } : null,
    range: selected && tab === 'archive' ? { from: selected.performedOn, to: selected.performedOn } : null,
    viewText: t('nav.title') })

  const watchPicker = useRef<HTMLInputElement>(null)
  const importWatch = useMutation({ mutationFn: (file: File) => importSmartwatchExam(personId, file), onSuccess: async (created) => {
    await Promise.all([ecgKeys.all, ['thea'], ['timeline'], ['summary']].map((queryKey) => client.invalidateQueries({ queryKey })))
    setKind('all'); setSearch(''); setTab('archive')
    navigate(`/ecg/${created.id}?tab=traces`)
    toast(t('traces.imported'))
  }, onError: (error) => toast(errorMessage(error, t, 'ecg'), { tone: 'error' }) })
  const remove = useMutation({ mutationFn: deleteExam, onSuccess: async () => {
    setDeleteId(null)
    navigate('/ecg')
    await Promise.all([ecgKeys.all, ['thea'], ['timeline'], ['summary']].map((queryKey) => client.invalidateQueries({ queryKey })))
    toast(t('common:state.deleted'))
  }, onError: (error) => toast(errorMessage(error, t), { tone: 'error' }) })
  const openNew = () => setForm('new')
  return <Page title={t('nav.title')} actions={<><PersonBadge name={personName} color={personColor} />{canWrite && <>
    <Button icon="upload" busy={importWatch.isPending} onClick={() => watchPicker.current?.click()}>{t('importWatchExam')}</Button>
    <input ref={watchPicker} type="file" accept=".csv,text/csv" hidden onChange={(e) => { const file = e.target.files?.[0]; if (file) importWatch.mutate(file); e.target.value = '' }} />
    <Button variant="primary" icon="plus" onClick={openNew}>{t('new')}</Button>
  </>}</>}>
    <AreaNavButton>{t('context.chooseArea')}</AreaNavButton>
    <div className="stack ecg-page">
      <Tabs active={tab} onChange={setTab} tabs={[{ id: 'archive', label: t('archive'), count: exams.length }, { id: 'compare', label: t('compare.title') }]} />
      {query.isPending ? <LoadingLine label={t('common:state.loading')} /> : query.isError ? <EmptyState error icon="alert" title={t('loadError')} text={errorMessage(query.error, t)} /> : exams.length === 0 ? <EmptyState icon="activity" title={t('empty.title')} text={t('empty.text')} action={canWrite ? <Button variant="primary" icon="plus" onClick={openNew}>{t('new')}</Button> : undefined} /> : <>
        <div className="toolbar ecg-toolbar">
          <Select aria-label={t('fields.kind')} value={kind} onChange={(e) => setKind(e.target.value as EcgKind | 'all')} options={[{ value: 'all', label: t('all') }, ...KINDS.map((value) => ({ value, label: t(`kind.${value}`) }))]} />
          <label className="search"><Icon name="search" /><Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t('search')} aria-label={t('search')} /></label>
        </div>
        {!filtered.length ? <EmptyState compact icon="filter" title={t('empty.filtered')} /> : tab === 'compare' ? <Compare key={kind + needle} exams={filtered} /> : <>
          <section className="ecg-archive" aria-label={t('archive')}>
            <div className="row wrap ecg-archive-head">
              <span className="muted small">{t('context.archiveCount', { count: filtered.length })}</span>
              <span className="spacer" />
              <Button size="small" variant="ghost" aria-expanded={archiveExpanded} aria-controls="ecg-archive-records" icon="chevron-down" onClick={() => setArchiveExpanded(!archiveExpanded)}>{t(archiveExpanded ? 'context.hideArchive' : 'context.showArchive')}</Button>
            </div>
            <div className="ecg-archive-scroll" hidden={!archiveExpanded} id="ecg-archive-records" tabIndex={0} role="region" aria-label={t('context.archiveRecords')}><Table<EcgExam> dense caption={t('archive')} rows={filtered} rowKey={(exam) => exam.id} selectedKey={selected?.id} onRowClick={(exam) => navigate(`/ecg/${exam.id}`)} columns={[
            { key: 'date', header: t('fields.performedOn'), render: (exam) => formatDate(exam.performedOn) },
            { key: 'title', header: t('fields.title'), render: (exam) => <><strong>{exam.title}</strong><small className="muted ecg-row-kind">{t(`kind.${exam.kind}`)}</small></> },
            { key: 'rate', header: t('fields.heartRateBpm'), numeric: true, render: (exam) => metricValue(exam.heartRateBpm, '/min') },
            { key: 'qtc', header: 'QTc', numeric: true, render: (exam) => metricValue(exam.qtcMs, 'ms') },
            { key: 'source', header: t('sources.short'), render: (exam) => <span className="row ecg-source-icons">{(exam.reports ?? []).length > 0 && <Icon name="document" aria-label={t('sources.title')} />}{(exam.traceCount ?? 0) > 0 && <Icon name="activity" aria-label={t('trace.title')} />}{(exam.commentCount ?? 0) > 0 && <Icon name="note" aria-label={t('studio.comments')} />}</span> },
            ]} /></div>
          </section>
          {selected && <ExamDetails key={selected.id} exam={selected} canWrite={canWrite} onEdit={() => setForm('edit')} onDelete={() => setDeleteId(selected.id)} />}
        </>}
      </>}
    </div>
    {form && canWrite && (form === 'new' || selected) && <EcgForm key={form === 'new' ? 'new' : selected?.id} exam={form === 'edit' ? selected : null} personId={personId} personName={personName} onClose={() => setForm(null)} onSaved={(saved) => { setForm(null); setKind('all'); setSearch(''); setTab('archive'); navigate(`/ecg/${saved.id}`) }} />}
    <Dialog open={deleteId !== null} title={t('delete.title')} onClose={() => setDeleteId(null)} footer={<><Button variant="ghost" onClick={() => setDeleteId(null)}>{t('common:actions.cancel')}</Button><Button variant="danger-primary" busy={remove.isPending} onClick={() => deleteId && remove.mutate(deleteId)}>{t('common:actions.delete')}</Button></>}><p>{t('delete.text')}</p></Dialog>
  </Page>
}

function NoPersonEcgPage() {
  const { t } = useTranslation('ecg')
  useTheaContext({ module: 'ecg', screen: 'list', personId: null, viewText: t('nav.title') })
  return <Page title={t('nav.title')}><EmptyState icon="users" title={t('noPerson')} /></Page>
}

export default function EcgPage() {
  const { person } = useActivePerson()
  if (!person) return <NoPersonEcgPage />
  return <PersonEcgPage key={person.id} personId={person.id} personName={person.displayName} personColor={person.color} canWrite={person.canWrite} />
}
