/** Small shared pieces of the labs module: neutral flag chip, segmented control, source view. */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { cx } from '@/core/ui'
import { documentPageUrl } from '../api'

/**
 * Position relative to the lab's printed reference: neutral chip with text (never colour alone, never red –
 * docs/design.md §1.5 + hard rule "no alarm visuals for health values").
 */
export function FlagChip({ flag }: { flag: 'H' | 'L' | '!' | string | null | undefined }) {
  const { t } = useTranslation('labs')
  if (!flag) return null
  const title = flag === 'H' ? t('flag.above') : flag === 'L' ? t('flag.below') : flag === '!' ? t('flag.qualitative') : t('flag.printed')
  return (
    <span className="lab-flag" title={title} aria-label={title}>
      {flag}
    </span>
  )
}

/**
 * Matrix marker for a value outside the printed reference: ↑ above, ↓ below, ! qualitative difference.
 * Decorative only – the cell carries the position as screen-reader text (never colour or symbol alone).
 */
export function OutMark({ flag }: { flag: string | null | undefined }) {
  if (!flag) return null
  const symbol = flag === 'H' ? '↑' : flag === 'L' ? '↓' : '!'
  return (
    <span className="lab-mark" aria-hidden="true">
      {symbol}
    </span>
  )
}

export interface SegOption<T extends string> {
  value: T
  label: string
}

/** `.seg` – segmented buttons with aria-pressed. */
export function Seg<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: SegOption<T>[]
  value: T
  onChange: (value: T) => void
  label: string
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Tab "Quelle": page image of the source document (`.source-view` / `.paper`) or the kind of source. */
export function SourceView({
  documentId,
  pageNo,
  source,
  labName,
}: {
  documentId: string | null | undefined
  pageNo?: number | null
  source?: string | null
  labName?: string | null
}) {
  const { t } = useTranslation('labs')
  if (!documentId) {
    return (
      <div className="stack">
        <p className="muted small">{t('source.none')}</p>
        {source && <p className="small">{t('source.kind', { kind: t(`source.kinds.${source}`, { defaultValue: source }) })}</p>}
        {labName && <p className="small">{labName}</p>}
      </div>
    )
  }
  return (
    <div className="stack">
      <div className="row wrap">
        <span className="small">{t('source.page', { page: pageNo || 1 })}</span>
        <span className="spacer" />
        <Link className="text-btn" to={`/documents/${documentId}`}>
          {t('source.openDocument')}
        </Link>
      </div>
      <div className={cx('source-view', 'lab-source')}>
        <div className="paper">
          <img src={documentPageUrl(documentId, pageNo)} alt={t('source.pageAlt', { page: pageNo || 1 })} loading="lazy" />
        </div>
      </div>
    </div>
  )
}
