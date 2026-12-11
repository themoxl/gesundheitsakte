/**
 * ECG detail ("Herz & EKG" studio): Befund · Original · Kurven · Analyse · Kommentare · KI-Auswahl. Keeps what must
 * survive switching tabs (selected trace, AI selection and its draft, the focused comment) and opens the dialogs
 * (reconstruction, comment).
 */
import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel } from '@/core/layout/Portals'
import { Button, useToast, Tabs } from '@/core/ui'
import type { EcgExam } from './api'
import { AnalysisTab } from './AnalysisTab'
import { BasketTab, basketKey, EMPTY_DRAFT, type BasketDraft, type BasketItem } from './BasketTab'
import { CommentDialog, type CommentAnchor } from './CommentDialog'
import { CommentsTab } from './CommentsTab'
import { EcgDetailsContext, EcgHelp, EcgNotesContext, type EcgContextTab } from './EcgContext'
import { EcgSources } from './EcgSources'
import { OriginalTab } from './OriginalTab'
import { ReconstructDialog, type ReconstructMode } from './ReconstructDialog'
import { listComments, listTraces, MAX_BASKET, studioKeys, type AiItem, type Comment, type Rect, type SourceDoc } from './studio'
import { TracesTab } from './TracesTab'

export const STUDIO_TABS = ['report', 'original', 'traces', 'analysis', 'comments', 'basket'] as const
export type StudioTab = (typeof STUDIO_TABS)[number]

export function EcgStudio({ exam, canWrite, report }: { exam: EcgExam; canWrite: boolean; report: (openOriginal: () => void, openContextTab: (tab: EcgContextTab) => void) => ReactNode }) {
  const { t } = useTranslation('ecg')
  const toast = useToast()
  const { openContext, closeContext } = useLayout()
  const [contextTab, setContextTab] = useState<EcgContextTab>('details')
  const [params] = useSearchParams()
  const initial = params.get('tab')
  const [tab, setTab] = useState<StudioTab>(STUDIO_TABS.includes(initial as StudioTab) ? (initial as StudioTab) : 'report')
  const [traceId, setTraceId] = useState<string | null>(params.get('trace'))
  const [focusComment, setFocusComment] = useState<string | null>(params.get('comment'))
  const [basket, setBasket] = useState<BasketItem[]>([])
  const [draft, setDraft] = useState<BasketDraft>(EMPTY_DRAFT)
  const [commentDialog, setCommentDialog] = useState<{ anchor: CommentAnchor | null; editing: Comment | null } | null>(null)
  const [reconstruct, setReconstruct] = useState<{ mode: ReconstructMode; doc: SourceDoc; pageNo: number; crop: Rect | null } | null>(null)
  const traces = useQuery({ queryKey: studioKeys.traces(exam.id), queryFn: () => listTraces(exam.id) })
  const comments = useQuery({ queryKey: studioKeys.comments(exam.id), queryFn: () => listComments(exam.id) })
  const traceList = traces.data ?? []
  const commentList = comments.data?.items ?? []
  const openContextTab = (next: EcgContextTab) => {
    setContextTab(next)
    openContext()
  }
  const showStudioTab = (next: StudioTab) => {
    setTab(next)
    closeContext()
  }

  const addToBasket = (item: AiItem, label: string, extra: { reconstructed?: boolean } = {}) => {
    const key = basketKey(item)
    if (basket.some((entry) => entry.key === key)) {
      toast(t('basket.already'))
      return
    }
    if (basket.length >= MAX_BASKET) {
      toast(t('basket.full', { max: MAX_BASKET }), { tone: 'error' })
      return
    }
    const entry: BasketItem =
      item.kind === 'page'
        ? { key, kind: 'page', documentId: item.documentId!, pageNo: item.pageNo!, crop: item.crop!, label }
        : { key, kind: 'trace', traceId: item.traceId!, lead: item.lead ?? null, fromMs: item.fromMs!, toMs: item.toMs!, label, reconstructed: !!extra.reconstructed }
    setBasket((old) => [...old, entry])
    toast(t('basket.added', { count: basket.length + 1, max: MAX_BASKET }))
  }
  const jump = (comment: Comment) => {
    setFocusComment(comment.id)
    if (comment.target === 'page') setTab('original')
    else if (comment.target === 'trace' && comment.traceId) {
      setTraceId(comment.traceId)
      setTab('traces')
    }
  }
  const tabs = [
    { id: 'report', label: t('studio.report') },
    { id: 'original', label: t('studio.original'), count: (exam.reports ?? []).length || undefined },
    { id: 'traces', label: t('studio.traces'), count: traceList.length || undefined },
    { id: 'analysis', label: t('studio.analysis') },
    { id: 'comments', label: t('studio.comments'), count: commentList.length || undefined },
    { id: 'basket', label: basket.length ? `${t('basket.title')} (${basket.length})` : t('basket.title') },
  ]
  return (
    <div className="stack ecg-studio">
      <Tabs tabs={tabs} active={tab} onChange={(id) => setTab(id as StudioTab)} label={t('studio.label')} />
      <div className="row wrap ecg-context-actions" role="group" aria-label={t('context.title')}>
        <Button size="small" variant="ghost" icon="panel-right" onClick={() => openContextTab('details')}>{t('context.openDetails')}</Button>
        <Button size="small" variant="ghost" icon="document" onClick={() => openContextTab('source')}>{t('context.openSources')}</Button>
        <Button size="small" variant="ghost" icon="note" onClick={() => openContextTab('notes')}>{t('context.openNotes')}</Button>
        <Button size="small" variant="ghost" icon="info" onClick={() => openContextTab('help')}>{t('context.openHelp')}</Button>
      </div>
      <div className="ecg-studio-body" role="tabpanel" aria-label={tabs.find((x) => x.id === tab)?.label as string}>
        {tab === 'report' ? report(() => setTab('original'), openContextTab) : null}
        {tab === 'original' ? (
          <OriginalTab
            examId={exam.id}
            canWrite={canWrite}
            comments={commentList}
            traces={traceList}
            focusComment={focusComment}
            basketFull={basket.length >= MAX_BASKET}
            onDigitize={(doc, pageNo, crop) => setReconstruct({ mode: 'scan', doc, pageNo, crop })}
            onVector={(doc, pageNo, crop) => setReconstruct({ mode: 'vector', doc, pageNo, crop })}
            onComment={(selection, doc, pageNo) =>
              setCommentDialog({ anchor: { target: 'page', documentId: doc.documentId, pageNo, shape: selection?.shape ?? null }, editing: null })
            }
            onBasket={(doc, pageNo, crop) => addToBasket({ kind: 'page', documentId: doc.documentId, pageNo, crop }, doc.label)}
            onOpenTrace={(id) => {
              setTraceId(id)
              setTab('traces')
            }}
            onOpenComment={(id) => {
              setFocusComment(id)
              setTab('comments')
            }}
          />
        ) : null}
        {tab === 'traces' ? (
          <TracesTab
            exam={exam}
            traces={traceList}
            loading={traces.isPending}
            comments={commentList}
            canWrite={canWrite}
            selectedId={traceId}
            onSelectTrace={setTraceId}
            focusComment={focusComment}
            basketFull={basket.length >= MAX_BASKET}
            onComment={({ trace, lead, range }) =>
              setCommentDialog({
                anchor: { target: 'trace', traceId: trace.id, traceLabel: trace.label, lead, fromMs: range?.fromMs ?? null, toMs: range?.toMs ?? null },
                editing: null,
              })
            }
            onBasket={({ trace, lead, range }) =>
              addToBasket({ kind: 'trace', traceId: trace.id, lead, fromMs: range.fromMs, toMs: range.toMs }, trace.label, { reconstructed: trace.reconstructed })
            }
          />
        ) : null}
        {tab === 'analysis' ? <AnalysisTab exam={exam} traces={traceList} selectedId={traceId} onSelectTrace={setTraceId} /> : null}
        {tab === 'comments' ? (
          <CommentsTab
            comments={commentList}
            canWrite={canWrite}
            focusComment={focusComment}
            onNew={() => setCommentDialog({ anchor: null, editing: null })}
            onEdit={(comment) => setCommentDialog({ anchor: null, editing: comment })}
            onJump={jump}
          />
        ) : null}
        {tab === 'basket' ? (
          <BasketTab
            examId={exam.id}
            personId={exam.personId}
            items={basket}
            canWrite={canWrite}
            onRemove={(key) => setBasket((old) => old.filter((item) => item.key !== key))}
            onClear={() => setBasket([])}
            draft={draft}
            onDraft={(patch) => setDraft((old) => ({ ...old, ...patch }))}
          />
        ) : null}
      </div>
      <ContextPanel initiallyOpen={false} active={contextTab} onActiveChange={(id) => setContextTab(id as EcgContextTab)} tabs={[
        { id: 'details', content: <EcgDetailsContext exam={exam} onOpenReport={() => showStudioTab('report')} onOpenTraces={() => showStudioTab('traces')} onOpenComments={() => showStudioTab('comments')} /> },
        { id: 'source', content: <EcgSources exam={exam} canWrite={canWrite} onOpenOriginal={() => showStudioTab('original')} /> },
        { id: 'notes', content: <EcgNotesContext exam={exam} canWrite={canWrite} onOpenComments={() => showStudioTab('comments')} /> },
        { id: 'help', label: t('help.tab'), content: <EcgHelp /> },
      ]} />
      {commentDialog && canWrite ? (
        <CommentDialog
          examId={exam.id}
          personId={exam.personId}
          anchor={commentDialog.anchor}
          editing={commentDialog.editing}
          onClose={() => setCommentDialog(null)}
          onSaved={(comment) => setFocusComment(comment.id)}
        />
      ) : null}
      {reconstruct && canWrite ? (
        <ReconstructDialog
          mode={reconstruct.mode}
          examId={exam.id}
          documentId={reconstruct.doc.documentId}
          pageNo={reconstruct.pageNo}
          crop={reconstruct.crop}
          onClose={() => setReconstruct(null)}
          onSaved={(trace) => {
            setReconstruct(null)
            setTraceId(trace.id)
            setTab('traces')
          }}
        />
      ) : null}
    </div>
  )
}
