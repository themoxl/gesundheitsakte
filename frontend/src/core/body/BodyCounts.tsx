/**
 * What the record holds for a row of the index or a chip: the number of entries and, set apart by a small
 * ring (the mark of measurements on the figure), the number of lab values and vital signs. A row with values
 * but without entries shows only the values: it is not empty.
 */
import { useTranslation } from 'react-i18next'
import { cx } from '@/core/ui'

export interface BodyCountsProps {
  count: number
  measurements: number
  className?: string
}

export function BodyCounts({ count, measurements, className }: BodyCountsProps) {
  const { t } = useTranslation('body')
  // Read out as "Leber, 5 Messwerte" or "Schilddrüse, 1 Eintrag, 2 Messwerte".
  const entries = count > 0 || measurements === 0
  return (
    <span className={cx('body-counts', className)}>
      {entries && (
        <span>
          <span aria-hidden="true">{count}</span>
          <span className="sr-only">{`, ${t('overview.count', { count })}`}</span>
        </span>
      )}
      {measurements > 0 && (
        <span className="body-counts-values">
          <span className="body-ring" aria-hidden="true" />
          <span aria-hidden="true">{measurements}</span>
          <span className="sr-only">{`, ${t('measurements.count', { count: measurements })}`}</span>
        </span>
      )}
    </span>
  )
}
