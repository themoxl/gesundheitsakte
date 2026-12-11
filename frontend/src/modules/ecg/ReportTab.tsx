import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatNumber } from '@/core/format'
import { Badge, Button, Icon, Panel } from '@/core/ui'
import { METRICS, type EcgExam } from './api'
import type { EcgContextTab } from './EcgContext'
import { JournalContext } from './JournalContext'

const GROUPS = [
  { title: 'heart', keys: ['heartRateBpm', 'durationMinutes'] },
  { title: 'intervals', keys: ['prMs', 'qrsMs', 'qtMs', 'qtcMs'] },
  { title: 'axis', keys: ['axisDeg'] },
] as const

/** A literal excerpt, never a generated summary. The full text retains every original line break. */
export function VerbatimText({ text }: { text: string }) {
  const { t } = useTranslation('ecg')
  const id = useId()
  const [expanded, setExpanded] = useState(false)
  const lines = text.split('\n')
  const preview = lines.slice(0, 5).join('\n').slice(0, 460).trimEnd()
  const long = preview.length < text.trimEnd().length
  if (!long) return <p className="ecg-verbatim">{text}</p>
  return (
    <div className="stack ecg-verbatim-block">
      {!expanded && <span className="eyebrow muted">{t('report.excerpt')}</span>}
      <p className="ecg-verbatim" id={id}>{expanded ? text : `${preview}…`}</p>
      <Button size="small" variant="ghost" className="ecg-expand-text" aria-expanded={expanded} aria-controls={id} onClick={() => setExpanded(!expanded)}>
        {t(expanded ? 'report.collapse' : 'report.expand')}
      </Button>
    </div>
  )
}

export function ReportTab({ exam, canWrite, onOpenOriginal, onOpenContext }: { exam: EcgExam; canWrite: boolean; onOpenOriginal: () => void; onOpenContext: (tab: EcgContextTab) => void }) {
  const { t } = useTranslation('ecg')
  const available = METRICS.filter(({ key }) => exam[key] != null)
  const missing = METRICS.filter(({ key }) => exam[key] == null)
  return (
    <div className="stack ecg-report-tab">
      <Panel title={t('measurements')} actions={<Badge tone="neutral">{t('report.available', { available: available.length, total: METRICS.length })}</Badge>}>
        <div className="stack">
          {available.length ? (
            <div className="ecg-measurement-groups">
              {GROUPS.map(({ title, keys }) => {
                const metrics = available.filter(({ key }) => (keys as readonly string[]).includes(key))
                return metrics.length > 0 ? (
                  <section key={title} className="ecg-measurement-group" aria-label={t(`report.groups.${title}`)}>
                    <h4 className="eyebrow muted">{t(`report.groups.${title}`)}</h4>
                    <dl className="ecg-metrics">
                      {metrics.map(({ key, unit }) => (
                        <div key={key} className="ecg-metric">
                          <dt>{t(`fields.${key}`)}</dt>
                          <dd>{formatNumber(exam[key]!)} <span className="ecg-metric-unit">{unit}</span></dd>
                          {key === 'qtcMs' && exam.qtcMethod && <small className="muted">{exam.qtcMethod}</small>}
                        </div>
                      ))}
                    </dl>
                  </section>
                ) : null
              })}
            </div>
          ) : <p className="muted small">{t('report.noMeasurements')}</p>}
          {exam.qtcMethod && exam.qtcMs == null && <p className="muted small">{t('fields.qtcMethod')}: {exam.qtcMethod}</p>}
          {missing.length > 0 && available.length > 0 && (
            <p className="muted small ecg-missing-metrics">{t('report.missing')}: {missing.map(({ key }) => t(`fields.${key}`)).join(' · ')}</p>
          )}
          <div className="row wrap ecg-report-context">
            <span className="muted small">{t('report.measurementsHint')}</span>
            <Button icon="info" variant="ghost" size="small" onClick={() => onOpenContext('help')}>{t('report.explainMeasurements')}</Button>
            <Link to={`/trends?date=${exam.performedOn}`} className="btn ghost small"><Icon name="activity" />{t('report.openTrends')}</Link>
          </div>
        </div>
      </Panel>
      <div className="ecg-report-body">
        <Panel title={t('fields.findings')} className="ecg-report-copy">
          {exam.rhythmText && <div className="ecg-reported-rhythm stack">
            <h4 className="eyebrow muted">{t('fields.rhythmText')}</h4>
            <VerbatimText key={`${exam.id}:rhythm`} text={exam.rhythmText} />
          </div>}
          {exam.findings ? <VerbatimText key={`${exam.id}:findings`} text={exam.findings} /> : <p className="muted small">{t('noFindings')}</p>}
        </Panel>
        <div className="ecg-report-sources">
          <Panel title={t('sources.title')} actions={<Button size="small" variant="ghost" icon="panel-right" onClick={() => onOpenContext('source')}>{t('context.manageSources')}</Button>}>
            <div className="stack">
              {(exam.reports ?? []).length === 0 ? <p className="muted small">{t('sources.empty')}</p> : (exam.reports ?? []).map((report) => <Link key={report.id} to={`/documents/${report.id}`} className="row wrap"><Icon name="document" /><span>{report.label || report.id}</span></Link>)}
              {(exam.reports ?? []).length > 0 && <Button size="small" variant="ghost" icon="document" onClick={onOpenOriginal}>{t('report.openOriginal')}</Button>}
              <p className="muted small">{t('context.sourceHint')}</p>
            </div>
          </Panel>
        </div>
      </div>
      <JournalContext exam={exam} canWrite={canWrite} />
    </div>
  )
}
