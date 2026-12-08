/**
 * "Reichweite" of the active person's medications: stock of the linked packages ÷ daily amount of the current
 * schedule (backend `GET /api/v1/pharmacy/overview` -> `reach[]`). A plain calculation, never a recommendation.
 */
import { useTranslation } from 'react-i18next'
import { formatDate, formatNumber, todayIso } from '@/core/format'
import { Badge, LoadingLine, Panel, Table } from '@/core/ui'
import type { ReachItem } from './api'

export interface ReachPanelProps {
  personName: string
  reach: ReachItem[] | undefined
  loading: boolean
  leadDays: number | undefined
}

export function ReachPanel({ personName, reach, loading, leadDays }: ReachPanelProps) {
  const { t } = useTranslation('pharmacy')
  const today = todayIso()
  return (
    <Panel
      className="pha-reach"
      title={t('reach.title', { name: personName })}
      actions={leadDays !== undefined ? <span className="muted tiny">{t('reach.leadDays', { count: leadDays })}</span> : undefined}
    >
      {loading ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : !reach || reach.length === 0 ? (
        <p className="muted small">{t('reach.empty')}</p>
      ) : (
        <Table<ReachItem>
          caption={t('reach.caption')}
          rows={reach}
          rowKey={(r) => r.medicationId}
          dense
          columns={[
            { key: 'name', header: t('reach.columns.medication'), render: (r) => r.name },
            { key: 'schedule', header: t('reach.columns.schedule'), render: (r) => r.scheduleLabel ?? '–' },
            {
              key: 'stock',
              header: t('reach.columns.stock'),
              numeric: true,
              render: (r) =>
                r.stock === null ? (
                  '–'
                ) : (
                  <span title={r.countedOn ? t('reach.countedOn', { date: formatDate(r.countedOn) }) : undefined}>
                    {formatNumber(r.stock)} {r.unit ?? ''}
                  </span>
                ),
            },
            {
              key: 'until',
              header: t('reach.columns.until'),
              render: (r) =>
                r.status === 'ok' && r.reachUntil ? (
                  <span className="num">
                    {formatDate(r.reachUntil)}
                    {r.days !== null && <span className="muted small"> · {t('reach.days', { count: r.days })}</span>}
                  </span>
                ) : (
                  <span className="muted small">{t(`reach.status.${r.status}`)}</span>
                ),
            },
            {
              key: 'reorder',
              header: t('reach.columns.reorder'),
              render: (r) =>
                r.status === 'ok' && r.reorderBy ? (
                  r.reorderBy <= today ? (
                    <Badge tone="warn" className="pha-state">
                      <span aria-hidden="true">!</span> {formatDate(r.reorderBy)} · {t('reach.reached')}
                    </Badge>
                  ) : (
                    <span className="num">{formatDate(r.reorderBy)}</span>
                  )
                ) : (
                  '–'
                ),
            },
          ]}
        />
      )}
      <p className="muted tiny pha-reach-hint">{t('reach.hint')}</p>
    </Panel>
  )
}
