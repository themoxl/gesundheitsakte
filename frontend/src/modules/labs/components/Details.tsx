/** Right sidebar "Details" for a selected lab value or derived marker (raw values as printed, reference). */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api, unwrap } from '@/core/api'
import { formatDate, formatDateTime } from '@/core/format'
import { useLayout } from '@/core/layout/LayoutProvider'
import { Badge, KeyValue, LoadingLine } from '@/core/ui'
import type { DerivedMarker, LabCode } from '../api'
import { formatRange, formatValueWithUnit, referenceMessage, referenceStatus, unitLabel, type RangeLike, type ReferenceStatus } from '../units'
import { FlagChip } from './bits'

export interface ValueSelection {
  kind: 'value'
  observationId: string
  name: string
  code: string | null
  date: string
  valueNum: number | null
  comparator: string | null
  valueText: string | null
  unit: string | null
  refLow: number | null
  refHigh: number | null
  refText: string | null
  refComparator?: RangeLike['refComparator']
  referenceStatus?: ReferenceStatus
  labFlag: string | null
  out: 'H' | 'L' | '!' | null
  labName: string | null
  documentId: string | null
  pageNo: number | null
  converted: boolean
  decimals: number | null
  count?: number
}

export interface DerivedSelection {
  kind: 'derived'
  markerId: string
  name: string
  date: string
  valueNum: number
  unit: string
  decimals: number | null
}

export type LabSelection = ValueSelection | DerivedSelection

export function useValueDetail(observationId: string | null) {
  return useQuery({
    queryKey: ['labs', 'value', observationId],
    queryFn: () => unwrap(api.GET('/api/v1/labs/values/{value_id}', { params: { path: { value_id: observationId! } } })),
    enabled: observationId !== null,
  })
}

function TrendLink({ to, onOpenTrend }: { to: string; onOpenTrend?: (to: string) => void }) {
  const { t } = useTranslation('labs')
  return (
    <Link className="btn" to={to} onClick={(event) => {
      if (!onOpenTrend || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
      event.preventDefault()
      onOpenTrend(to)
    }}>
      {t('details.openTrend')}
    </Link>
  )
}

export function ValueDetails({ selection, showTrendLink = true, canWrite = false, onOpenTrend }: {
  selection: ValueSelection
  showTrendLink?: boolean
  canWrite?: boolean
  onOpenTrend?: (to: string) => void
}) {
  const { t } = useTranslation('labs')
  const detail = useValueDetail(selection.observationId)
  const { setDrawer } = useLayout()
  const value = detail.data
  const range = formatRange(selection, selection.decimals)
  const printed = value
    ? [value.rawValue, value.rawUnit].filter(Boolean).join(' ') || null
    : null
  return (
    <div className="stack">
      <h3>{selection.name}</h3>
      <div className="lab-big-value">
        <span className="num">{formatValueWithUnit(selection, selection.decimals)}</span>
        <FlagChip flag={selection.out} />
      </div>
      <KeyValue
        items={[
          [t('details.date'), formatDate(selection.date)],
          [t('details.reference'), range ?? t('details.noReference')],
          [t('details.position'), t(referenceMessage[referenceStatus(selection)])],
          [t('details.labFlag'), selection.labFlag ?? '–'],
          [t('details.lab'), selection.labName ?? '–'],
        ]}
      />
      {selection.converted && <p className="tiny muted">{t('details.converted')}</p>}
      {selection.count !== undefined && selection.count > 1 && <p className="tiny muted">{t('details.multiple', { count: selection.count })}</p>}
      <section className="stack">
        <h4>{t('details.printed')}</h4>
        {detail.isPending ? (
          <LoadingLine label={t('common:state.loading')} />
        ) : value ? (
          <KeyValue
            items={[
              [t('details.rawName'), value.rawName ?? '–'],
              [t('details.rawValue'), printed ?? '–'],
              [t('details.rawReference'), value.rawReference ?? '–'],
              [t('details.source'), t(`source.kinds.${value.source}`, { defaultValue: value.source })],
              [t('details.verified'), value.verifiedAt ? formatDateTime(value.verifiedAt) : t('details.unverified')],
            ]}
          />
        ) : null}
        {value?.note && <p className="small">{value.note}</p>}
      </section>
      {showTrendLink && selection.code && (
        <TrendLink to={`/labs/${selection.code}`} onOpenTrend={onOpenTrend} />
      )}
      {canWrite && (
        <Link className="btn" to={`/labs?tab=recommendations&observation=${encodeURIComponent(selection.observationId)}`}
          onClick={() => setDrawer('')}>
          {t('trend.addRecommendation')}
        </Link>
      )}
    </div>
  )
}

export function MarkerInfo({ marker, codes }: { marker: DerivedMarker; codes: LabCode[] }) {
  const { t, i18n } = useTranslation('labs')
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const nameOf = (id: string) => codes.find((c) => c.id === id)?.names[lang] ?? id
  return (
    <div className="stack">
      <Badge tone="neutral">{t('derived.badge')}</Badge>
      <KeyValue
        items={[
          [t('derived.formula'), <code key="f" className="mono">{marker.formula}</code>],
          [
            t('derived.inputs'),
            marker.inputs
              .map((input) => {
                const fallbacks = marker.fallbackInputs[input] ?? []
                const unit = marker.inputUnits[input]
                const label = `${nameOf(input)}${unit ? ` (${unitLabel(unit)})` : ''}`
                return fallbacks.length ? `${label} ${t('derived.or')} ${fallbacks.map(nameOf).join(', ')}` : label
              })
              .join(' · '),
          ],
          [t('derived.window'), t('derived.sameDay')],
          [t('derived.unit'), unitLabel(marker.unit) || '–'],
        ]}
      />
      {marker.description && <p className="small">{marker.description[lang] ?? marker.description.de}</p>}
      <section className="stack">
        <h4>{t('derived.reference')}</h4>
        <p className="small">{marker.reference}</p>
        {marker.sourceUrl && (
          <a className="text-btn" href={marker.sourceUrl} target="_blank" rel="noreferrer noopener">
            {t('derived.sourceLink')}
          </a>
        )}
      </section>
      <p className="tiny muted">{t('derived.noTargets')}</p>
    </div>
  )
}

export function DerivedDetails({ selection, marker, codes, onOpenTrend }: {
  selection: DerivedSelection
  marker: DerivedMarker | undefined
  codes: LabCode[]
  onOpenTrend?: (to: string) => void
}) {
  const { t } = useTranslation('labs')
  return (
    <div className="stack">
      <h3>{selection.name}</h3>
      <div className="lab-big-value">
        <span className="num">{formatValueWithUnit({ valueNum: selection.valueNum, unit: selection.unit }, selection.decimals)}</span>
      </div>
      <KeyValue items={[[t('details.date'), formatDate(selection.date)]]} />
      {marker && <MarkerInfo marker={marker} codes={codes} />}
      <TrendLink to={`/labs/derived/${selection.markerId}`} onOpenTrend={onOpenTrend} />
    </div>
  )
}
