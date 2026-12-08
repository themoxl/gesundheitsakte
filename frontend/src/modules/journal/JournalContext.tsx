import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatDateTime, formatNumber } from '@/core/format'
import { LoadingLine } from '@/core/ui'
import { eventContext, journalKeys, type JournalEvent } from './api'

const UNITS: Record<string, string> = { 'mm[Hg]': 'mmHg', Cel: '°C', '/min': '/min', '{beat}/min': '/min', 'kg/m2': 'kg/m²' }

export function JournalContext({ event }: { event: JournalEvent }) {
  const { t } = useTranslation('journal')
  const query = useQuery({ queryKey: journalKeys.context(event.id), queryFn: () => eventContext(event.id), enabled: event.endAt !== null, staleTime: 0 })
  if (!event.endAt) return <p className="muted small">{t('context.pointHint')}</p>
  const windows = query.data?.windows ?? []
  return <section className="stack journal-context">
    <h3>{t('context.title')}</h3>
    <p className="tiny muted">{t('context.hint')}</p>
    {windows.length > 0 && <div className="journal-window-diagram" role="group" aria-label={t('context.diagram')}>
      {windows.map((window) => <span key={window.key} data-window={window.key} className="journal-window-segment" style={{ flexGrow: Math.max(0, Date.parse(window.endAt) - Date.parse(window.startAt)) }} title={`${formatDateTime(window.startAt)} – ${formatDateTime(window.endAt)}`}>
        {t(`context.windows.${window.key}`)}
      </span>)}
    </div>}
    {query.isPending ? <LoadingLine label={t('common:state.loading')} /> : query.isError ? <p className="field-error" role="alert">{errorMessage(query.error, t)}</p> : windows.length === 0 ? <p className="small muted">{t('context.empty')}</p> : windows.map((window) => (
      <div className="journal-window" key={window.key}>
        <h4>{t(`context.windows.${window.key}`)}</h4><div className="tiny muted">{formatDateTime(window.startAt)} – {formatDateTime(window.endAt)}</div>
        {window.metrics.length ? <dl className="journal-window-values">{window.metrics.map((metric) => {
          const unit = metric.unit ? UNITS[metric.unit] ?? metric.unit : ''
          return <div key={`${metric.code}:${metric.unit}`}><dt>{t(`context.metrics.${metric.code}`, { defaultValue: metric.code })}</dt><dd className="num"><strong>Ø {formatNumber(metric.mean, 1)} {unit}</strong><span className="tiny muted">{t('context.range', { min: formatNumber(metric.min, 1), max: formatNumber(metric.max, 1), count: metric.count, unit })}</span></dd></div>
        })}</dl> : <p className="small muted">{t('context.emptyWindow')}</p>}
      </div>
    ))}
  </section>
}
