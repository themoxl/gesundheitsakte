/**
 * Document detail (`.main.fill`): page thumbnails in the left slot, a folder tree of the person's documents
 * (`.doc-workspace`, toggle in the page actions) next to the pdf.js viewer (or image) in the middle,
 * details (+ links) / extracted text (search with highlight) / notes on the right.
 * „Teilen“ / „Herunterladen“ sit in the page head, so a phone reaches them without opening the side panel.
 * Deep links from search hits: `?page=<n>&q=<words>` open the page and the text tab with the words marked.
 * Switching documents in the tree keeps the right tab and the zoom; the page resets to `?page=` or 1, and the
 * previous document stays visible until the next one has loaded (no layout jump).
 */
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, errorMessage, unwrap } from '@/core/api'
import { ContextPanel, Page, SidebarSlot } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { EmptyState, IconButton, LoadingLine } from '@/core/ui'
import { documentKeys, isProcessing, thumbUrl } from './api'
import { DocumentDetails, DocumentTextPanel } from './DocumentPanels'
import { DocumentShareActions } from './DocumentShareActions'
import { DocumentNotesTab } from './DocumentSummary'
import { DocumentTree, readTreePrefs, writeTreePrefs } from './DocumentTree'

const PdfViewer = lazy(() => import('./PdfViewer'))

const pageParam = (params: URLSearchParams) => Math.max(1, Number(params.get('page')) || 1)

/** Like `useDocument`, but keeps the previous document while the next one loads (tree navigation). */
function useDocumentKeepPrevious(id: string | undefined) {
  return useQuery({
    queryKey: documentKeys.detail(id ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/documents/{document_id}', { params: { path: { document_id: id! } } })),
    enabled: Boolean(id),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data && isProcessing(query.state.data) ? 2000 : false),
  })
}

export default function DocumentDetailPage() {
  const { t } = useTranslation('documents')
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const { persons } = useActivePerson()
  const query = useDocumentKeepPrevious(id)
  const doc = query.data
  const [params] = useSearchParams()
  const [page, setPage] = useState(() => pageParam(params))
  const initialQuery = params.get('q') ?? ''
  const [tab, setTab] = useState(initialQuery ? 'text' : 'details')
  const [zoom, setZoom] = useState(1.4)
  const [treeOpen, setTreeOpen] = useState(() => readTreePrefs().open)
  const person = persons.find((p) => p.id === doc?.personId)

  // Another document (tree, search hit): start at ?page= or page 1; tab and zoom stay.
  const shownId = useRef(id)
  useEffect(() => {
    if (shownId.current === id) return
    shownId.current = id
    setPage(pageParam(params))
  }, [id, params])

  const showTree = (open: boolean) => {
    setTreeOpen(open)
    writeTreePrefs({ open })
  }

  useTheaContext({
    module: 'documents',
    screen: 'detail',
    personId: doc?.personId ?? null,
    entities: doc ? [{ type: 'document', id: doc.id, label: doc.title }] : [],
    selection: doc ? { type: 'document_page', id: `${doc.id}:${page}`, label: t('text.page', { page }) } : null,
    viewText: doc ? `${t('nav.title')} › ${doc.title || doc.originalFilename}` : t('nav.title'),
  })

  const breadcrumb = (
    <>
      <Link to="/documents">{t('nav.title')}</Link>
      <span aria-hidden="true">›</span>
    </>
  )

  if (query.isPending) {
    return (
      <Page title={t('nav.title')} breadcrumb={breadcrumb}>
        <LoadingLine label={t('common:state.loading')} />
      </Page>
    )
  }
  if (query.error || !doc) {
    return (
      <Page title={t('nav.title')} breadcrumb={breadcrumb}>
        <EmptyState error icon="alert" title={errorMessage(query.error, t)} action={<Link to="/documents">{t('common:actions.back')}</Link>} />
      </Page>
    )
  }

  const isPdf = doc.mime === 'application/pdf'
  const pageNumbers = Array.from({ length: doc.pageCount }, (_, i) => i + 1)

  return (
    <Page
      fill
      title={doc.title || doc.originalFilename}
      breadcrumb={breadcrumb}
      actions={
        <>
          <IconButton
            icon="folder"
            className="doc-tree-toggle"
            label={treeOpen ? t('tree.hide') : t('tree.show')}
            pressed={treeOpen}
            onClick={() => showTree(!treeOpen)}
          />
          {isPdf && (
            <>
              <IconButton icon="zoom-out" label={t('viewer.zoomOut')} onClick={() => setZoom((z) => Math.max(0.6, z - 0.2))} />
              <IconButton icon="zoom-in" label={t('viewer.zoomIn')} onClick={() => setZoom((z) => Math.min(3, z + 0.2))} />
            </>
          )}
          <DocumentShareActions
            key={doc.id}
            url={doc.fileUrl}
            filename={doc.originalFilename}
            mime={doc.mime}
            title={doc.title || doc.originalFilename}
          />
        </>
      }
    >
      {pageNumbers.length > 0 && !isProcessing(doc) && (
        <SidebarSlot>
          <div className="nav-section">{t('pages', { count: doc.pageCount })}</div>
          <div className="doc-thumbs">
            {pageNumbers.map((n) => (
              <button key={n} type="button" className="doc-thumb" aria-current={n === page} onClick={() => setPage(n)}>
                <img src={thumbUrl(doc.id, n, 160)} alt="" loading="lazy" />
                <span>{t('text.page', { page: n })}</span>
              </button>
            ))}
          </div>
        </SidebarSlot>
      )}
      <div className="doc-workspace">
        {treeOpen && <DocumentTree personId={doc.personId} currentId={id ?? doc.id} onCollapse={() => showTree(false)} />}
        <div className="doc-workspace-main">
          {isPdf ? (
            <Suspense fallback={<LoadingLine label={t('viewer.loading')} />}>
              <PdfViewer url={doc.fileUrl} page={page} zoom={zoom} />
            </Suspense>
          ) : (
            <div className="doc-stage">
              <div className="paper">
                <img src={doc.fileUrl} alt={doc.title || doc.originalFilename} />
              </div>
            </div>
          )}
        </div>
      </div>
      <ContextPanel
        active={tab}
        onActiveChange={setTab}
        tabs={[
          {
            id: 'details',
            content: <DocumentDetails key={doc.id} doc={doc} canWrite={person?.canWrite ?? false} onDeleted={() => navigate('/documents')} />,
          },
          {
            id: 'text',
            label: t('tabs.text'),
            content: <DocumentTextPanel doc={doc} initialQuery={initialQuery} activePage={page} onJump={setPage} />,
          },
          { id: 'notes', content: <DocumentNotesTab key={doc.id} doc={doc} canWrite={person?.canWrite ?? false} onJump={setPage} /> },
        ]}
      />
    </Page>
  )
}
