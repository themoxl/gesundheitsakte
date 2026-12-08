/** Settings › Diagnosen: status of the local ICD-10-GM import and how to run it (data is never shipped). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatDateTime, formatNumber } from '@/core/format'
import { Badge, EmptyState, KeyValue, LoadingLine, Panel } from '@/core/ui'
import { conditionKeys, icdStatus } from './api'
import './conditions.css'

export const BFARM_URL = 'https://www.bfarm.de/DE/Kodiersysteme/Klassifikationen/ICD/ICD-10-GM/_node.html'
export const IMPORT_COMMAND = 'py -3.12 -m uv run app import-icd10gm <Datei>'

export function IcdSettings() {
  const { t } = useTranslation('conditions')
  const status = useQuery({ queryKey: conditionKeys.icdStatus, queryFn: icdStatus })
  return (
    <div className="stack cond-settings">
      <Panel
        title={t('settings.icdTitle')}
        actions={
          status.data ? (
            <Badge tone={status.data.count > 0 ? 'ok' : 'neutral'}>
              {status.data.count > 0 ? t('settings.imported') : t('settings.notImported')}
            </Badge>
          ) : null
        }
      >
        {status.isPending && <LoadingLine label={t('common:state.loading')} />}
        {status.error && <EmptyState compact error icon="alert" title={errorMessage(status.error, t)} />}
        {status.data && (
          <KeyValue
            items={[
              [t('settings.count'), formatNumber(status.data.count)],
              [t('settings.version'), status.data.version || '–'],
              [t('settings.format'), status.data.sourceFormat ? t(`settings.formats.${status.data.sourceFormat}`, { defaultValue: status.data.sourceFormat }) : '–'],
              [t('settings.importedAt'), status.data.importedAt ? formatDateTime(status.data.importedAt) : '–'],
            ]}
          />
        )}
      </Panel>
      <Panel title={t('settings.howTitle')}>
        <p className="small">{t('settings.why')}</p>
        <ol className="small cond-steps">
          <li>
            {t('settings.step1')} <span className="mono cond-url">{BFARM_URL}</span>
          </li>
          <li>{t('settings.step2')}</li>
          <li>
            {t('settings.step3')}
            <pre className="mono cond-cli">
              <code>{`cd backend\n${IMPORT_COMMAND}`}</code>
            </pre>
          </li>
        </ol>
        <p className="tiny muted">{t('settings.notice')}</p>
      </Panel>
    </div>
  )
}
