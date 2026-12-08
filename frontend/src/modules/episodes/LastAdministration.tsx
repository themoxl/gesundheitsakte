/**
 * "Letzte Gabe: … vor 4 h 10 min" – a live fact (re-rendered every minute). Deliberately shows only the
 * elapsed time since the last recorded administration: never a next dose, interval or countdown.
 */
import { useTranslation } from 'react-i18next'
import { formatDateTime } from '@/core/format'
import { administrationText, type Administration } from './api'
import { formatAgo, useNow } from './time'

export function LastAdministration({
  last,
  running = true,
  className,
}: {
  last: Pick<Administration, 'medicationLabel' | 'doseText' | 'at'> | null | undefined
  running?: boolean
  className?: string
}) {
  const { t } = useTranslation('episodes')
  const now = useNow()
  if (!last) return <p className={className ?? 'muted small'}>{t('last.none')}</p>
  const what = administrationText(last)
  const text = running
    ? t('last.line', { what, ago: formatAgo(now - new Date(last.at).getTime(), t) })
    : t('last.lineAt', { what, at: formatDateTime(last.at) })
  return (
    <p className={className ?? 'epi-last'} data-testid="epi-last-administration">
      {text}
    </p>
  )
}
