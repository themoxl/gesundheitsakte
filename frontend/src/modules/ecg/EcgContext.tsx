/** Context for a recorded ECG. No interpretation or classification of personal measurements. */
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { NotesPanel } from '@/core/notes'
import { Button, KeyValue } from '@/core/ui'
import type { EcgExam } from './api'
import { VerbatimText } from './ReportTab'

export type EcgContextTab = 'details' | 'source' | 'notes' | 'help'

export function EcgDetailsContext({ exam, onOpenReport, onOpenTraces, onOpenComments }: {
  exam: EcgExam
  onOpenReport: () => void
  onOpenTraces: () => void
  onOpenComments: () => void
}) {
  const { t } = useTranslation('ecg')
  return <div className="stack ecg-context-content">
    <h3>{exam.title}</h3>
    <KeyValue items={[
      [t('fields.performedOn'), formatDate(exam.performedOn)],
      [t('fields.kind'), t(`kind.${exam.kind}`)],
      [t('fields.recordedBy'), exam.recordedBy || '—'],
      [t('sources.title'), (exam.reports ?? []).length],
      [t('studio.traces'), exam.traceCount ?? 0],
      [t('studio.comments'), exam.commentCount ?? 0],
    ]} />
    <p className="muted small">{t('context.detailsHint')}</p>
    <Button size="small" icon="document" onClick={onOpenReport}>{t('studio.report')}</Button>
    <Button size="small" icon="activity" onClick={onOpenTraces}>{t('studio.traces')}</Button>
    <Button size="small" icon="note" onClick={onOpenComments}>{t('studio.comments')}</Button>
  </div>
}

export function EcgNotesContext({ exam, canWrite, onOpenComments }: { exam: EcgExam; canWrite: boolean; onOpenComments: () => void }) {
  const { t } = useTranslation('ecg')
  return <div className="stack ecg-context-content">
    <h3>{t('report.personalNotes')}</h3>
    {exam.note && <div className="ecg-legacy-note"><h4 className="eyebrow muted">{t('fields.note')}</h4><VerbatimText key={`${exam.id}:notes`} text={exam.note} /></div>}
    <NotesPanel targetType="ecg_exam" targetId={exam.id} canWrite={canWrite} compact />
    <p className="muted small">{t('context.commentsHint')}</p>
    <Button size="small" icon="note" onClick={onOpenComments}>{t('context.showComments')}</Button>
  </div>
}

/** A deliberately schematic example (not a person's measurement, not a reference ECG). */
export function EcgHelp() {
  const { t } = useTranslation('ecg')
  return <div className="stack ecg-context-content ecg-help">
    <h3>{t('help.title')}</h3>
    <p>{t('help.intro')}</p>
    <figure className="ecg-help-figure">
      <svg viewBox="0 0 300 164" role="img" aria-label={t('help.diagramLabel')}>
        <path className="ecg-help-baseline" d="M10 95H290" />
        <path className="ecg-help-wave" d="M10 95H34 C40 95 43 78 52 78 C63 78 67 95 79 95 H101 L112 103 L126 28 L139 119 L151 95 H184 C197 95 204 61 223 61 C242 61 248 95 264 95 H290" />
        <g className="ecg-help-wave-label" textAnchor="middle"><text x="52" y="68">P</text><text x="126" y="18">QRS</text><text x="223" y="51">T</text></g>
        <g className="ecg-help-interval">
          <path d="M34 123V130H101V123 M101 123V130H151V123" />
          <path d="M101 146V153H264V146" />
        </g>
        <g className="ecg-help-interval-label" textAnchor="middle"><text x="67" y="141">PQ / PR</text><text x="126" y="141">QRS</text><text x="182" y="163">QT</text></g>
      </svg>
      <figcaption className="muted small">{t('help.diagramCaption')}</figcaption>
    </figure>
    <dl className="ecg-help-glossary">
      {(['p', 'qrs', 't', 'pr', 'qt', 'qtc', 'axis', 'rate', 'lead'] as const).map((term) => <div key={term}><dt>{t(`help.terms.${term}.title`)}</dt><dd>{t(`help.terms.${term}.text`)}</dd></div>)}
    </dl>
    <p className="muted small">{t('help.disclaimer')}</p>
  </div>
}
