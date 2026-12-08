/**
 * Status of one catalog rule for one disease. Wording always says "laut Katalog"; due states use the sober
 * `warn` tone with text, never danger/red (docs/design.md: no alarm visuals for health data).
 */
import { useTranslation } from 'react-i18next'
import { Badge, type Tone } from '@/core/ui'
import { formatMonth, localName, type RuleStatus } from './api'

const TONES: Record<RuleStatus['status'], Tone> = {
  current: 'ok',
  complete: 'ok',
  due_soon: 'warn',
  due: 'warn',
  open: 'warn',
  no_entry: 'neutral',
  not_recorded: 'neutral',
}

export function useAgeText() {
  const { t } = useTranslation('immunizations')
  return (rule: Pick<RuleStatus, 'ageMin' | 'ageMax'>) =>
    rule.ageMin === null && rule.ageMax === null
      ? ''
      : rule.ageMax === null
        ? t('age.from', { min: rule.ageMin })
        : t('age.range', { min: rule.ageMin ?? 0, max: rule.ageMax })
}

export function useIntervalText() {
  const { t } = useTranslation('immunizations')
  return (rule: Pick<RuleStatus, 'intervalYears' | 'intervalMonths'>) =>
    [
      rule.intervalYears ? t('interval.years', { count: rule.intervalYears }) : '',
      rule.intervalMonths ? t('interval.months', { count: rule.intervalMonths }) : '',
    ]
      .filter(Boolean)
      .join(' ')
}

/** Short status text, e.g. "fällig seit 03/2025" or "offen (0/2, 9–14 J.)". */
export function useStatusText() {
  const { t } = useTranslation('immunizations')
  const ageText = useAgeText()
  return (rule: RuleStatus) => {
    const counts = { counted: rule.dosesCounted, required: rule.dosesRequired ?? 0, age: ageText(rule) }
    switch (rule.status) {
      case 'current':
      case 'due_soon':
      case 'due':
        return t(`status.${rule.status}`, { date: formatMonth(rule.dueOn) })
      case 'complete':
      case 'open':
      case 'not_recorded':
        return t(`status.${rule.status}`, counts)
      default:
        return t('status.no_entry')
    }
  }
}

export function RuleStatusBadge({ rule }: { rule: RuleStatus }) {
  const statusText = useStatusText()
  return (
    <Badge tone={TONES[rule.status]} className="imm-status">
      {statusText(rule)}
    </Badge>
  )
}

export function ReviewBadge() {
  const { t } = useTranslation('immunizations')
  return (
    <Badge tone="neutral" className="imm-review" title={t('rule.needsReviewHint')}>
      {t('rule.needsReview')}
    </Badge>
  )
}

/** Source of a rule: text plus the original URL as an external link. */
export function RuleSource({ rule }: { rule: Pick<RuleStatus, 'source' | 'sourceUrl'> }) {
  const { t } = useTranslation('immunizations')
  return (
    <span className="tiny muted imm-source">
      {t('rule.source')}:{' '}
      {rule.sourceUrl ? (
        <a href={rule.sourceUrl} target="_blank" rel="noreferrer">
          {rule.source}
        </a>
      ) : (
        rule.source
      )}
    </span>
  )
}

/** "Td-Auffrischung laut Katalog: [fällig seit 03/2025] [Regel ungeprüft]" + source. */
export function RuleLine({ rule, showSource = true }: { rule: RuleStatus; showSource?: boolean }) {
  const { t, i18n } = useTranslation('immunizations')
  return (
    <div className="imm-rule">
      <div className="imm-rule-main">
        <span className="imm-rule-name">{t('rule.perCatalog', { rule: localName(rule.names, i18n.language) })}</span>
        <RuleStatusBadge rule={rule} />
        {rule.needsReview && <ReviewBadge />}
      </div>
      {showSource && <RuleSource rule={rule} />}
    </div>
  )
}
