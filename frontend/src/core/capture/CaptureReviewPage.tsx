/**
 * Review queue item (design.md §3 "Prüf-Warteschlange", `.main.fill`): source left, fields right.
 *
 * Keys (never in inputs, never inside Thea): j/k next/previous field · e edit · Enter confirm field ·
 * Esc (in an input) back to the field · Ctrl+Enter apply. Enter alone never applies.
 * Unconfirmed AI values are violet dashed (`.field.is-ki`) until a human confirms or edits them.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '@/core/api'
import { aiErrorMessage } from '@/core/ai'
import { bodyKeys } from '@/core/body/api'
import { formatDateTime } from '@/core/format'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { captureReviewerFor } from '@/core/registry'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Dialog, EmptyState, Icon, LoadingLine, PersonBadge, useToast } from '@/core/ui'
import {
  applyCapture,
  captureKeys,
  discardCapture,
  getCapture,
  getDocument,
  getDocumentText,
  kindLabel,
  listCaptures,
  listSchemas,
  retryCapture,
  savePayload,
  saveReview,
  type Capture,
  type CaptureCheck,
} from './api'
import { GenericReviewer } from './GenericReviewer'
import { CaptureReviewProvider, type CaptureReviewState } from './ReviewContext'
import { findValueBox, getAt, leafFields, payloadLeaves, prettify, decodeToken, type JsonSchema } from './schema'
import { SourcePane, type SourceMark } from './SourcePane'
import type { ExtendedCaptureReviewerProps } from './types'
import './capture.css'

interface FieldRef {
  pointer: string
  label: string
}

function rowSelector(pointer: string): string {
  return `[data-pointer="${pointer.replace(/["\\]/g, '\\$&')}"]`
}

export function captureErrorText(code: string | null | undefined, t: TFunction): string {
  if (!code) return t('errors.unknown')
  if (code.startsWith('provider_')) return t(`errors.${code}`, { defaultValue: t('errors.provider', { code: code.slice(9) }) })
  return t(`errors.${code}`, { defaultValue: t('errors.unknown') })
}

export default function CaptureReviewPage() {
  const { captureId = '' } = useParams()
  const { t, i18n } = useTranslation('capture')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const toast = useToast()
  const { persons } = useActivePerson()
  const { openContext } = useLayout()

  const captureQuery = useQuery({
    queryKey: captureKeys.detail(captureId),
    queryFn: () => getCapture(captureId),
    refetchInterval: (query) => (query.state.data?.status === 'extracting' ? 1500 : false),
  })
  const capture = captureQuery.data
  const schemas = useQuery({ queryKey: captureKeys.schemas, queryFn: listSchemas, staleTime: 300_000 })
  const documentId = capture?.documentId ?? null
  const documentQuery = useQuery({
    queryKey: captureKeys.document(documentId ?? ''),
    queryFn: () => getDocument(documentId!),
    enabled: documentId !== null,
  })
  const textQuery = useQuery({
    queryKey: captureKeys.text(documentId ?? ''),
    queryFn: () => getDocumentText(documentId!),
    enabled: documentId !== null,
    staleTime: 300_000,
  })
  const queue = useQuery({
    queryKey: captureKeys.queue(capture?.personId ?? null),
    queryFn: () => listCaptures({ personId: capture!.personId, status: 'review', limit: 100 }),
    enabled: capture !== undefined,
  })

  const [draft, setDraft] = useState<Record<string, unknown>>({})
  const [dirty, setDirty] = useState(false)
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set())
  const [focused, setFocused] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [discarding, setDiscarding] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const loadedVersion = useRef<string | null>(null)

  // Load the server state into the draft (new capture or a fresh server version while nothing is edited)
  useEffect(() => {
    if (!capture) return
    const version = `${capture.id}:${capture.updatedAt}`
    if (loadedVersion.current === version) return
    if (dirty && loadedVersion.current?.startsWith(`${capture.id}:`)) return
    loadedVersion.current = version
    setDraft(capture.payload ?? {})
    setConfirmed(new Set(capture.confirmed ?? []))
    setDirty(false)
  }, [capture, dirty])
  useEffect(() => {
    setFocused(null)
    setPage(1)
    setNotice(null)
  }, [captureId])

  const schemaInfo = schemas.data?.find((s) => s.kind === capture?.kind)
  const reviewer = capture ? captureReviewerFor(capture.kind) : undefined
  const label = capture ? kindLabel(schemas.data, capture.kind, i18n.language) : ''
  const person = persons.find((p) => p.id === capture?.personId)
  const readOnly = capture ? capture.status === 'applied' || capture.status === 'discarded' || capture.status === 'extracting' : true
  const aiExtracted = Boolean(capture?.hasExtraction)

  const fields: FieldRef[] = useMemo(() => {
    if (!reviewer && schemaInfo) {
      return leafFields(schemaInfo.jsonSchema as JsonSchema, draft).map((f) => ({ pointer: f.pointer, label: f.label }))
    }
    return payloadLeaves(draft).map((pointer) => ({ pointer, label: prettify(decodeToken(pointer.split('/').pop() ?? pointer)) }))
  }, [reviewer, schemaInfo, draft])
  const labelFor = useCallback((pointer: string) => fields.find((f) => f.pointer === pointer)?.label ?? pointer, [fields])

  const checksByPointer = useMemo(() => {
    const map = new Map<string, CaptureCheck[]>()
    for (const check of capture?.checks ?? []) {
      if (!check.item) continue
      map.set(check.item, [...(map.get(check.item) ?? []), check])
    }
    return map
  }, [capture?.checks])
  const isUnverified = useCallback((pointer: string) => aiExtracted && !confirmed.has(pointer), [aiExtracted, confirmed])

  // --- source marks ------------------------------------------------------------------------
  const marks: SourceMark[] = useMemo(() => {
    const list: SourceMark[] = []
    for (const check of capture?.checks ?? []) {
      if (check.rule !== 'value_in_text' || check.status !== 'ok' || !check.item || !check.pageNo || check.bbox?.length !== 4) continue
      list.push({ pointer: check.item, pageNo: check.pageNo, bbox: check.bbox as SourceMark['bbox'], ki: isUnverified(check.item) })
    }
    if (focused && !list.some((m) => m.pointer === focused) && textQuery.data) {
      const hit = findValueBox(textQuery.data.pages, getAt(draft, focused))
      if (hit) list.push({ pointer: focused, pageNo: hit.pageNo, bbox: hit.bbox, ki: isUnverified(focused), fallback: true })
    }
    return list
  }, [capture?.checks, focused, textQuery.data, draft, isUnverified])

  useEffect(() => {
    const mark = marks.find((m) => m.pointer === focused)
    if (mark) setPage(mark.pageNo)
  }, [focused, marks])

  // --- mutations -----------------------------------------------------------------------------
  const store = useCallback(
    (next: Capture) => {
      queryClient.setQueryData(captureKeys.detail(next.id), next)
      void queryClient.invalidateQueries({ queryKey: ['capture', 'list'] })
      void queryClient.invalidateQueries({ queryKey: ['capture', 'counts'] })
      void queryClient.invalidateQueries({ queryKey: ['thea'] })
    },
    [queryClient],
  )
  const reviewMutation = useMutation({
    mutationFn: (list: string[]) => saveReview(captureId, list),
    onSuccess: (next) => store(next),
  })
  const saveMutation = useMutation({
    mutationFn: async () => {
      const saved = await savePayload(captureId, draft)
      loadedVersion.current = `${saved.id}:${saved.updatedAt}`
      setDraft(saved.payload)
      setDirty(false)
      let result = saved
      if (aiExtracted && (saved.status === 'review' || saved.status === 'error')) result = await saveReview(captureId, [...confirmed])
      loadedVersion.current = `${result.id}:${result.updatedAt}`
      return result
    },
    onSuccess: (next) => {
      store(next)
      setNotice(null)
    },
    onError: (error) => setNotice(aiErrorMessage(error, t)),
  })

  const goNext = useCallback(() => {
    const next = queue.data?.items.find((c) => c.id !== captureId && c.status === 'review')
    navigate(next ? `/capture/${next.id}` : '/capture')
  }, [queue.data, captureId, navigate])

  const finish = useCallback(
    async (module: string) => {
      await queryClient.invalidateQueries({ queryKey: ['capture'] })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      await queryClient.invalidateQueries({ queryKey: [module] })
    },
    [queryClient],
  )
  const applyMutation = useMutation({
    mutationFn: async () => {
      if (dirty) await saveMutation.mutateAsync()
      return applyCapture(captureId)
    },
    onSuccess: async (next) => {
      queryClient.setQueryData(captureKeys.detail(next.id), next)
      await finish(next.module)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['timeline'] }),
      ])
      toast(t('review.applied'))
      goNext()
    },
    onError: (error) => setNotice(aiErrorMessage(error, t)),
  })
  const discardMutation = useMutation({
    mutationFn: () => discardCapture(captureId),
    onSuccess: async (next) => {
      setDiscarding(false)
      queryClient.setQueryData(captureKeys.detail(next.id), next)
      await finish(next.module)
      toast(t('review.discarded'))
      goNext()
    },
  })
  const retryMutation = useMutation({
    mutationFn: () => retryCapture(captureId),
    onSuccess: (next) => {
      loadedVersion.current = null
      store(next)
      setNotice(null)
    },
    onError: (error) =>
      setNotice(error instanceof ApiError && error.code === 'preview_required' ? t('review.retryCloud') : aiErrorMessage(error, t)),
  })

  // --- focus / confirm / keyboard ------------------------------------------------------------
  const focusRow = useCallback((pointer: string) => {
    setFocused(pointer)
    const element = document.querySelector<HTMLElement>(rowSelector(pointer))
    if (element && !element.contains(document.activeElement)) element.focus({ preventScroll: true })
    element?.scrollIntoView?.({ block: 'nearest' })
  }, [])

  const move = useCallback(
    (delta: number) => {
      if (fields.length === 0) return
      const index = fields.findIndex((f) => f.pointer === focused)
      const next = index === -1 ? (delta > 0 ? 0 : fields.length - 1) : Math.min(fields.length - 1, Math.max(0, index + delta))
      focusRow(fields[next].pointer)
    },
    [fields, focused, focusRow],
  )

  const confirmField = useCallback(
    (pointer: string) => {
      if (readOnly) return
      const next = new Set(confirmed).add(pointer)
      setConfirmed(next)
      if (dirty) saveMutation.mutate()
      else reviewMutation.mutate([...next])
      const index = fields.findIndex((f) => f.pointer === pointer)
      if (index >= 0 && index < fields.length - 1) focusRow(fields[index + 1].pointer)
    },
    [readOnly, confirmed, dirty, saveMutation, reviewMutation, fields, focusRow],
  )

  const canApply = capture?.status === 'review' && !applyMutation.isPending
  const apply = useCallback(() => {
    if (canApply) applyMutation.mutate()
  }, [canApply, applyMutation])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      const target = event.target as HTMLElement | null
      if (target?.closest?.('[data-thea], .context-panel') || document.querySelector('dialog[open]')) return
      const typing = Boolean(target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable))
      if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.altKey) {
        event.preventDefault()
        apply()
        return
      }
      if (typing) {
        if (event.key === 'Escape') {
          const row = target?.closest<HTMLElement>('[data-pointer]')
          if (row) {
            event.preventDefault()
            row.focus()
          }
        }
        return
      }
      if (event.altKey || event.ctrlKey || event.metaKey || (event.repeat && event.key === 'Enter')) return
      if (target && ['BUTTON', 'A', 'SUMMARY'].includes(target.tagName) && event.key === 'Enter') return
      if (event.key === 'j') move(1)
      else if (event.key === 'k') move(-1)
      else if (event.key === 'e' && focused) {
        document.querySelector<HTMLElement>(`${rowSelector(focused)} :is(input, select, textarea)`)?.focus()
      } else if (event.key === 'Enter' && focused) confirmField(focused)
      else return
      event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [apply, move, focused, confirmField])

  const reviewState: CaptureReviewState = useMemo(
    () => ({
      captureId,
      aiExtracted,
      readOnly,
      focusedPointer: focused,
      focus: (pointer) => setFocused(pointer),
      confirmed,
      isConfirmed: (pointer) => confirmed.has(pointer),
      isUnverified,
      checksFor: (pointer) => checksByPointer.get(pointer) ?? [],
      showPage: (pageNo) => setPage(pageNo),
      edited: (pointer) => {
        setDirty(true)
        setConfirmed((set) => (set.has(pointer) ? set : new Set(set).add(pointer)))
      },
    }),
    [captureId, aiExtracted, readOnly, focused, confirmed, isUnverified, checksByPointer],
  )

  const focusedLabel = focused ? labelFor(focused) : ''
  useTheaContext({
    module: 'capture',
    screen: 'review',
    personId: capture?.personId ?? null,
    entities: capture ? [{ type: 'capture', id: capture.id, label }] : [],
    selection: capture ? { type: 'capture', id: capture.id, label } : null,
    field: capture && focused ? { name: focused, label: focusedLabel, captureId: capture.id } : null,
    viewText: `${t('nav.title')} › ${t('review.title')}${label ? ` › ${label}` : ''}`,
  })

  if (captureQuery.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (!capture) {
    return (
      <div className="page-body">
        <EmptyState icon="search" title={t('review.notFound')} action={<Link to="/capture">{t('review.backToList')}</Link>} />
      </div>
    )
  }

  const onChange = (next: Record<string, unknown>) => {
    setDraft(next)
    setDirty(true)
  }
  const generalChecks = (capture.checks ?? []).filter((c) => !c.item && c.status !== 'ok')
  const unverifiedCount = aiExtracted ? fields.filter((f) => !confirmed.has(f.pointer)).length : 0
  const Reviewer = reviewer?.component as ComponentType<ExtendedCaptureReviewerProps> | undefined

  return (
    <Page
      fill
      title={label}
      breadcrumb={
        <>
          <Link to="/capture">{t('nav.title')}</Link>
          <span aria-hidden="true"> › </span>
          <span>{t('review.title')}</span>
        </>
      }
      actions={
        <>
          {person && <PersonBadge name={person.displayName} color={person.color} />}
          <Button size="small" icon="note" onClick={openContext}>{t('common:shell.tabs.notes')}</Button>
          {!readOnly && (
            <Button size="small" icon="check" disabled={!dirty} busy={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
              {t('review.save')}
            </Button>
          )}
          {capture.status !== 'applied' && capture.status !== 'discarded' && (
            <Button size="small" variant="danger" icon="trash" onClick={() => setDiscarding(true)}>
              {t('review.discard')}
            </Button>
          )}
          {capture.status !== 'applied' && capture.status !== 'discarded' && (
            <Button size="small" variant="primary" icon="check" disabled={!canApply} busy={applyMutation.isPending} onClick={apply} title={t('review.applyHint')}>
              {t('review.apply')}
            </Button>
          )}
        </>
      }
    >
      <SidebarSlot>
        <section className="rev-queue" aria-label={t('review.queue')}>
          <h4 className="eyebrow">{t('review.queue')}</h4>
          {queue.data && queue.data.items.length === 0 && <p className="tiny muted">{t('review.queueEmpty')}</p>}
          <ul className="list-plain">
            {queue.data?.items.map((item) => (
              <li key={item.id}>
                <Link className="rev-queue-item grow" to={`/capture/${item.id}`} aria-current={item.id === capture.id ? 'page' : undefined}>
                  <span>{kindLabel(schemas.data, item.kind, i18n.language)}</span>
                  <span className="tiny muted">{formatDateTime(item.createdAt)}</span>
                </Link>
                {item.hasExtraction && <Badge tone="ki">{t('status.ai')}</Badge>}
              </li>
            ))}
          </ul>
        </section>
      </SidebarSlot>
      <CaptureReviewProvider value={reviewState}>
        <div className="split rev-split">
          <div className="split-pane rev-source-pane">
            <SourcePane
              document={documentQuery.data}
              loading={documentId !== null && documentQuery.isPending}
              page={page}
              onPage={setPage}
              marks={marks}
              activePointer={focused}
              onMarkClick={focusRow}
              labelFor={labelFor}
            />
          </div>
          <div className="split-pane rev-fields-pane">
            <div className="rev-fields-head">
              <div className="row wrap">
                <Badge tone={capture.status === 'review' ? (aiExtracted ? 'ki' : 'neutral') : capture.status === 'applied' ? 'ok' : 'info'}>
                  {t(`status.${capture.status}`)}
                </Badge>
                {/* module reviewers (labs, medications ...) count confirmations per row themselves */}
                {aiExtracted && capture.status === 'review' && !reviewer && (
                  <span className="tiny muted">{t('review.unverified', { count: unverifiedCount })}</span>
                )}
                {capture.model && <span className="tiny muted mono">{capture.model}</span>}
              </div>
              <p className="tiny muted rev-legend" aria-label={t('keys.title')}>
                <kbd>j</kbd>/<kbd>k</kbd> {t('keys.move')} · <kbd>e</kbd> {t('keys.edit')} · <kbd>Enter</kbd> {t('keys.confirm')} · <kbd>Esc</kbd>{' '}
                {t('keys.leave')} · <kbd>Strg</kbd>+<kbd>Enter</kbd> {t('keys.apply')}
              </p>
            </div>
            {capture.status === 'extracting' && (
              <div className="rev-banner info" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>{t(capture.strategy === 'vision' ? 'review.extractingVision' : 'review.extracting')}</span>
              </div>
            )}
            {capture.status === 'error' && (
              <div className="rev-banner info" role="alert">
                <Icon name="info" />
                <div className="stack">
                  <strong>{captureErrorText(capture.error, t)}</strong>
                  <span className="small">{t('review.errorManual')}</span>
                  {capture.documentId && (
                    <span>
                      <Button size="small" icon="refresh" busy={retryMutation.isPending} onClick={() => retryMutation.mutate()}>
                        {t('review.retry')}
                      </Button>
                    </span>
                  )}
                </div>
              </div>
            )}
            {capture.status === 'applied' && (
              <div className="rev-banner ok" role="status">
                <Icon name="check" />
                <span>{t('review.appliedAt', { time: formatDateTime(capture.appliedAt) })}</span>
              </div>
            )}
            {capture.status === 'discarded' && (
              <div className="rev-banner" role="status">
                <span>{t('review.discardedState')}</span>
              </div>
            )}
            {notice && (
              <p className="field-error rev-notice" role="alert">
                {notice}
              </p>
            )}
            {generalChecks.length > 0 && (
              <ul className="rev-general-checks">
                {generalChecks.map((check, index) => (
                  <li key={index}>
                    <Badge tone="warn">
                      {check.status === 'fail' ? '! ' : ''}
                      {check.message || t(`rules.${check.rule}`, { defaultValue: check.rule })}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
            {capture.status !== 'extracting' &&
              (Reviewer ? (
                <Reviewer
                  captureId={capture.id}
                  kind={capture.kind}
                  payload={draft}
                  checks={capture.checks}
                  onChange={onChange}
                  focusedPointer={focused}
                  onFocusPointer={setFocused}
                  confirmed={[...confirmed]}
                  readOnly={readOnly}
                />
              ) : schemaInfo ? (
                <GenericReviewer
                  captureId={capture.id}
                  kind={capture.kind}
                  schema={schemaInfo.jsonSchema as JsonSchema}
                  payload={draft}
                  checks={capture.checks}
                  onChange={onChange}
                  readOnly={readOnly}
                />
              ) : schemas.isPending ? (
                <LoadingLine label={t('common:state.loading')} />
              ) : (
                <EmptyState compact icon="alert" title={t('errors.unknown_capture_kind')} />
              ))}
          </div>
        </div>
      </CaptureReviewProvider>
      <ContextPanel initiallyOpen={false} tabs={[{ id: 'notes', content: <NotesPanel targetType="capture" targetId={capture.id} canWrite={person?.canWrite ?? false} /> }]} />
      <Dialog
        open={discarding}
        title={t('review.discardTitle')}
        onClose={() => setDiscarding(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDiscarding(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={discardMutation.isPending} onClick={() => discardMutation.mutate()}>
              {t('review.discard')}
            </Button>
          </>
        }
      >
        <p>{t('review.discardText')}</p>
      </Dialog>
    </Page>
  )
}
