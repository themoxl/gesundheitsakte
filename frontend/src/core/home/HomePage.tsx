/**
 * Start page (docs/design.md §3 "Start"): open review queue, recently added documents and the dashboard widgets
 * contributed by modules (due reminders = widget "Fällig" of core/reminders, shown first); right sidebar: emergency
 * summary of the active person.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate } from '@/core/format'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { allDashboardWidgets } from '@/core/registry'
import { useTheaContext } from '@/core/thea'
import type { DashboardWidget } from '@/core/registry/types'
import { EmptyState, KeyValue, LoadingLine, Panel } from '@/core/ui'

/** Widgets with an order below this value come before the core panels (e.g. the reminders widget "Fällig"). */
const LEADING_WIDGET_ORDER = 10

function EmergencySummary({ personId }: { personId: string }) {
  const { t } = useTranslation('home')
  const summary = useQuery({
    queryKey: ['summary', personId, 'emergency'],
    queryFn: () =>
      unwrap(api.GET('/api/v1/summary/{person_id}', { params: { path: { person_id: personId }, query: { purpose: 'emergency' } } })),
  })
  if (summary.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (summary.isError) return <EmptyState compact error icon="alert" title={t('unavailable')} />
  if (!summary.data) return null
  return (
    <div className="stack">
      {summary.data.sections.map((section) => (
        <section key={section.key}>
          <h4>{t(section.titleKey, { defaultValue: section.title || section.key })}</h4>
          {section.items.length === 0 ? (
            <p className="muted small">{section.emptyText ?? t('common:state.empty')}</p>
          ) : (
            <KeyValue items={section.items.map((item) => [item.labelKey ? t(item.labelKey, { defaultValue: item.label }) : item.label, item.value || '–'])} />
          )}
        </section>
      ))}
    </div>
  )
}

export default function HomePage() {
  const { t } = useTranslation('home')
  const { person, personId } = useActivePerson()
  useTheaContext({ module: 'home', screen: 'home', personId: null, viewText: t('nav.title') })

  const reviews = useQuery({
    queryKey: ['capture', 'review'],
    queryFn: () => unwrap(api.GET('/api/v1/capture', { params: { query: { status: 'review', limit: 10 } } })),
  })
  const recent = useQuery({
    queryKey: ['documents', 'recent', personId],
    queryFn: () => unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId ?? undefined, limit: 6 } } })),
    enabled: personId !== null,
  })
  const widgets = allDashboardWidgets()
  const leading = widgets.filter((w) => (w.order ?? 100) < LEADING_WIDGET_ORDER)
  const trailing = widgets.filter((w) => (w.order ?? 100) >= LEADING_WIDGET_ORDER)
  const renderWidget = (widget: DashboardWidget) => (
    <Panel key={widget.id} title={widget.label ? t(widget.label) : undefined} className={widget.size === 'lg' ? 'dash-lg' : undefined}>
      <widget.component personId={personId} />
    </Panel>
  )

  return (
    <Page title={t('nav.title')} actions={person?.canWrite ? <Link className="btn" to="/notes?new=1">{t('notes:newTitle')}</Link> : undefined}>
      {!person && (
        <EmptyState icon="users" title={t('noPerson.title')} text={t('noPerson.text')} action={<Link className="btn primary" to="/persons">{t('noPerson.action')}</Link>} />
      )}
      <div className="dash-grid">
        {leading.map(renderWidget)}
        <Panel title={t('review.title')} actions={<Link className="text-btn" to="/capture">{t('review.open')}</Link>}>
          {reviews.isPending && <LoadingLine label={t('common:state.loading')} />}
          {reviews.isError && <p className="muted small" role="alert">{t('unavailable')}</p>}
          {reviews.data && reviews.data.total === 0 && <p className="muted small">{t('review.empty')}</p>}
          {reviews.data && reviews.data.total > 0 && <p>{t('review.count', { count: reviews.data.total })}</p>}
        </Panel>
        <Panel title={t('recent.title')} actions={<Link className="text-btn" to="/documents">{t('recent.all')}</Link>}>
          {personId && recent.isPending && <LoadingLine label={t('common:state.loading')} />}
          {recent.isError && <p className="muted small" role="alert">{t('unavailable')}</p>}
          {recent.data && recent.data.items.length === 0 && <p className="muted small">{t('recent.empty')}</p>}
          <ul className="list-plain">
            {recent.data?.items.map((d) => (
              <li key={d.id}>
                <Link className="grow" to={`/documents/${d.id}`}>
                  {d.title || d.originalFilename}
                </Link>
                <span className="tiny muted">{formatDate(d.documentDate ?? d.createdAt)}</span>
              </li>
            ))}
          </ul>
        </Panel>
        {trailing.map(renderWidget)}
      </div>
      {person && (
        <ContextPanel tabs={[
          { id: 'details', label: t('emergency.title'), content: <EmergencySummary personId={person.id} /> },
          { id: 'notes', content: <NotesPanel targetType="person" targetId={person.id} canWrite={person.canWrite} /> },
        ]} />
      )}
    </Page>
  )
}
