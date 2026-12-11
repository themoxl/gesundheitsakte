/** Plain-language help. Illustrations are schematic; they never contain personal
 * measurements, reference ranges or medical classifications. */
import { useTranslation } from 'react-i18next'
import { Icon } from '@/core/ui'
import type { VitalSlug } from './api'
import { TYPE_UNIT } from './format'
import { vitalIcons } from './TypeNav'

export function MetricGuide({ slug }: { slug: VitalSlug }) {
  const { t } = useTranslation('vitals')
  return (
    <div className="stack vit-guide">
      <h3>{t('guide.title', { type: t(`types.${slug}`) })}</h3>
      <p>{t(`guide.metrics.${slug}.definition`)}</p>
      <figure className="vit-guide-figure">
        {slug === 'bp' ? (
          <>
            <svg viewBox="0 0 220 86" fill="none" aria-hidden="true" className="vit-guide-bp">
              <path className="vit-guide-grid" d="M8 16h204M8 65h204" strokeDasharray="4 4" />
              <path className="vit-guide-wave" d="M8 65C25 65 29 16 53 16C74 16 79 65 107 65C124 65 129 16 153 16C174 16 179 65 207 65" />
              <circle className="vit-guide-sys" cx="53" cy="16" r="5" /><circle className="vit-guide-dia" cx="107" cy="65" r="5" />
              <text className="vit-guide-sys" x="63" y="12">SYS</text><text className="vit-guide-dia" x="117" y="79">DIA</text>
            </svg>
            <dl className="vit-guide-labels">
              <div><dt><i className="vit-mini-sys" />{t('components.systolic')} (SYS)</dt><dd>{t('guide.sys')}</dd></div>
              <div><dt><i className="vit-mini-dia" />{t('components.diastolic')} (DIA)</dt><dd>{t('guide.dia')}</dd></div>
            </dl>
          </>
        ) : slug === 'bmi' ? (
          <div className="vit-guide-formula" aria-label={t('guide.metrics.bmi.unit')}>
            <strong>BMI =</strong><span className="vit-guide-fraction"><span>{t('guide.weightKg')}</span><span>{t('guide.heightM')}²</span></span>
          </div>
        ) : (
          <div className="vit-guide-unit"><Icon name={vitalIcons[slug]} /><strong>{TYPE_UNIT[slug]}</strong></div>
        )}
        <figcaption className="tiny muted">{slug === 'bp' ? t('guide.schema') : t(`guide.metrics.${slug}.unit`)}</figcaption>
      </figure>
      <p className="small muted">{t(`guide.metrics.${slug}.context`)}</p>
      <div className="stack vit-guide-chart">
        <h4>{t('guide.chartTitle')}</h4>
        <div className="vit-guide-chart-line"><span className="vit-guide-dot" aria-hidden="true" /> <span>{t('guide.point')}</span></div>
        <div className="vit-guide-chart-line"><span className="vit-guide-range" aria-hidden="true" /> <span>{t('guide.range')}</span></div>
        <div className="vit-guide-chart-line"><span className="vit-guide-gap" aria-hidden="true" /> <span>{t('guide.gap')}</span></div>
        <p className="small muted">{t('guide.noAssessment')}</p>
      </div>
    </div>
  )
}
