import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { DashboardWidgetProps } from '@/core/registry/types'
import { checkupKeys, getStatus } from './api'
import { dueText, localized, StateBadge } from './shared'

/** Start page: checkups due now or soon according to the catalog (record only, warn tone with text). */
export function CheckupsWidget({ personId }: DashboardWidgetProps) {
  const { t, i18n } = useTranslation('checkups')
  const status = useQuery({
    queryKey: checkupKeys.status(personId ?? ''),
    queryFn: () => getStatus(personId!),
    enabled: personId !== null,
  })
  if (!personId) return <p className="muted small">{t('widget.choosePerson')}</p>
  if (status.isPending) return <p className="muted small">{t('common:state.loading')}</p>
  const due = (status.data?.items ?? []).filter((s) => s.state === 'due' || s.state === 'due_soon').slice(0, 5)
  return (
    <div className="stack chk-widget">
      {status.data?.birthDateMissing && <p className="small muted">{t('widget.birthDateMissing')}</p>}
      {due.length === 0 ? (
        <p className="small muted">{t('widget.none')}</p>
      ) : (
        <ul className="list-plain">
          {due.map((s) => (
            <li key={s.ruleId} className="chk-widget-row">
              <Link to={`/checkups?rule=${s.ruleId}`}>{localized(s.names, i18n.language)}</Link>
              <span className="small muted">{dueText(s, t)}</span>
              <StateBadge state={s.state} />
            </li>
          ))}
        </ul>
      )}
      <Link to="/checkups" className="small">
        {t('widget.open')}
      </Link>
    </div>
  )
}
