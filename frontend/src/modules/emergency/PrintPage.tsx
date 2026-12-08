/**
 * Printable emergency overview: light print layout (theme.css hides the shell in `@media print`), all summary
 * sections without links, never any Thea statements (thea.md §7: nothing in print or offline view).
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDateTime } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, LoadingLine } from '@/core/ui'
import { OfflineBanner } from './OfflineBanner'
import { SummarySections } from './SummarySections'
import { useEmergencySummary } from './useEmergencySummary'
import './emergency.css'

export default function PrintPage() {
  const { t } = useTranslation('emergency')
  const { person } = useActivePerson()
  const personId = person?.id ?? null
  const summary = useEmergencySummary(personId)

  useTheaContext({ module: 'emergency', screen: 'print', personId, viewText: t('print.title') })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  const data = summary.data
  return (
    <Page
      title={t('print.heading', { name: data?.summary.person.displayName ?? person.displayName })}
      breadcrumb={<Link to="/emergency">{t('nav.title')}</Link>}
      actions={
        <Button variant="primary" icon="document" onClick={() => window.print()}>
          {t('print.button')}
        </Button>
      }
    >
      <article className="emg-print">
        {summary.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : summary.error ? (
          <EmptyState error icon="alert" title={t('loadError')} text={errorMessage(summary.error, t)} />
        ) : data ? (
          <>
            {data.offlineSavedAt && <OfflineBanner savedAt={data.offlineSavedAt} />}
            <p className="emg-print-meta">
              {t('print.stand', { date: formatDateTime(data.summary.generatedAt) })}
            </p>
            <SummarySections sections={data.summary.sections} links={false} />
            <p className="emg-print-foot small muted">{t('print.footer')}</p>
          </>
        ) : null}
      </article>
    </Page>
  )
}
