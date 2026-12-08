import { useTranslation } from 'react-i18next'
import { formatDateTime } from '@/core/format'
import { Icon } from '@/core/ui'

/** Sober notice (never red) that the offline copy of this device is shown because the server is unreachable. */
export function OfflineBanner({ savedAt }: { savedAt: string }) {
  const { t } = useTranslation('emergency')
  return (
    <div className="note-strip emg-offline-banner" role="status">
      <Icon name="info" />
      <p>{t('offline.banner', { date: formatDateTime(savedAt) })}</p>
    </div>
  )
}
