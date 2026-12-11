/**
 * The panel beside the body figure: what the record holds for the selected body part, grouped by kind of
 * record. Choosing an entry opens it in the right context sidebar (the page does that); nothing here leaves the
 * body page except the quiet link to the timeline at the bottom and the modules' ways to record something new
 * about the selected part ("Hörtest erfassen" at the ear).
 */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { formatDate, formatDateTime } from '@/core/format'
import type { BodyAction } from '@/core/registry/types'
import { Icon, IconButton, LoadingLine } from '@/core/ui'
import { BODY_ENTRIES_LIMIT, type BodyEntry, type BodyMeasurementGroup } from './api'
import { BodyCounts } from './BodyCounts'
import { BodyMeasurements, measurementCount } from './BodyMeasurements'
import type { Target } from './figure/zones'

/** Kinds of record in the order they are listed; anything else follows by name. */
const MODULE_ORDER = ['conditions', 'procedures', 'imaging', 'ecg', 'documents', 'episodes']
/** Keeps the line of the count in place while the entries load (a non-breaking space). */
const NO_COUNT_YET = '\u00a0'

export function groupEntries(entries: readonly BodyEntry[]): Array<{ module: string; entries: BodyEntry[] }> {
  const groups = new Map<string, BodyEntry[]>()
  for (const entry of [...entries].sort((a, b) => b.at.localeCompare(a.at))) {
    groups.set(entry.module, [...(groups.get(entry.module) ?? []), entry])
  }
  const rank = (module: string) => (MODULE_ORDER.includes(module) ? MODULE_ORDER.indexOf(module) : MODULE_ORDER.length)
  return [...groups.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
    .map(([module, list]) => ({ module, entries: list }))
}

function Count({ count }: { count: number }) {
  const { t } = useTranslation('body')
  return (
    <span className="body-count">
      <span aria-hidden="true">{count}</span>
      <span className="sr-only">{t('overview.count', { count })}</span>
    </span>
  )
}

/** Shown while nothing is selected: what the marks mean and that a body part can be chosen. */
export function BodyHint() {
  const { t } = useTranslation('body')
  return (
    <aside className="body-panel" aria-label={t('figure.selection')}>
      <p className="body-panel-hint">{t('figure.hint')}</p>
      <ul className="body-legend">
        <li>
          <span className="body-legend-mark" data-mark="direct" aria-hidden="true" />
          {t('figure.legend.direct')}
        </li>
        <li>
          <span className="body-legend-mark" data-mark="region" aria-hidden="true" />
          {t('figure.legend.region')}
        </li>
        <li>
          <span className="body-legend-mark" data-mark="values" aria-hidden="true" />
          {t('figure.legend.values')}
        </li>
      </ul>
    </aside>
  )
}

export interface BodyEntriesLinks {
  /** The list narrowed to one of the target's areas; `null` shows all of them again. */
  part: (id: string | null) => string
  /** Everything in the region around the selection (stays on the body page). */
  region: string | null
  /** The same part on the head-and-neck detail plate. */
  detail: string | null
  /**
   * The timeline with this filter; the only link that leaves the page. `null` where the timeline cannot name
   * the filter (several areas at once, an area group).
   */
  timeline: string | null
}

export interface BodyEntriesProps {
  /** Name of the selection with its side: "Knie · rechts". */
  title: string
  target: Target
  /** Ways to record something new here, from the modules (`bodyActions`); the only other way off the page. */
  actions?: readonly BodyAction[]
  /** Area the list is narrowed to (one of `target.parts`). */
  only: string | null
  entries: { data?: BodyEntry[]; isPending: boolean; error: unknown }
  /** Lab values and vital signs of the selection; they load apart from the entries. */
  measurements: { data?: BodyMeasurementGroup[]; isLoading: boolean; error: unknown }
  selectedEntry: string | null
  onEntry: (entry: BodyEntry) => void
  onClose: () => void
  links: BodyEntriesLinks
  /** Label of the head-and-neck region, for the way into the detail plate. */
  detailLabel: string | null
}

export function BodyEntries({ title, target, actions = [], only, entries, measurements, selectedEntry, onEntry, onClose, links, detailLabel }: BodyEntriesProps) {
  const { t } = useTranslation('body')
  const loaded = entries.data
  const measured = measurementCount(measurements.data)
  const groups = loaded ? groupEntries(loaded) : []
  const region = target.region
  const regionName = region && (region.filter.side === 'left' || region.filter.side === 'right')
    ? `${region.label} · ${t(`figure.side.${region.filter.side}`)}`
    : region?.label
  const when = (entry: BodyEntry) => (entry.precision === 'date' ? formatDate(entry.at) : formatDateTime(entry.at))
  // Only areas where the record holds something: entries, lab values or vital signs.
  const chips = target.parts.filter((part) => part.count > 0 || part.measurements > 0)

  return (
    <aside className="body-panel" aria-label={t('figure.selection')}>
      <header className="body-panel-head">
        <div>
          <h2>{title}</h2>
          <p className="body-panel-count" aria-live="polite">
            {loaded
              ? loaded.length >= BODY_ENTRIES_LIMIT
                ? t('panel.more', { count: BODY_ENTRIES_LIMIT })
                : loaded.length > 0
                  ? t('overview.count', { count: loaded.length })
                  : t('figure.none')
              : NO_COUNT_YET}
            {loaded && measured > 0 && ` · ${t('measurements.count', { count: measured })}`}
          </p>
        </div>
        <IconButton icon="x" label={t('figure.clear')} onClick={onClose} />
      </header>
      {links.detail && detailLabel && (
        <Link className="btn small body-panel-detail" to={links.detail}>
          <Icon name="zoom-in" />
          {t('panel.detail', { label: detailLabel })}
        </Link>
      )}
      {actions.length > 0 && (
        <div className="row wrap body-panel-actions">
          {actions.map((action) => (
            <Link key={action.id} className="btn small" to={action.to}>
              <Icon name={action.icon} />
              {t(action.label)}
            </Link>
          ))}
        </div>
      )}
      {chips.length > 0 && (
        <nav className="body-chips" aria-label={t('panel.narrow')}>
          <Link className="body-chip" to={links.part(null)} aria-current={only === null ? 'true' : undefined}>
            {t('panel.all')}
          </Link>
          {chips.map((part) => (
            <Link key={part.id} className="body-chip" to={links.part(part.id)} aria-current={only === part.id ? 'true' : undefined}>
              {part.label}
              <BodyCounts count={part.count} measurements={part.measurements} />
            </Link>
          ))}
        </nav>
      )}
      <div className="body-panel-list">
        {entries.isPending && <LoadingLine label={t('common:state.loading')} />}
        {entries.error ? (
          <p className="body-panel-error" role="alert">
            {errorMessage(entries.error, t, 'body')}
          </p>
        ) : null}
        {loaded && loaded.length === 0 && measured === 0 && !measurements.isLoading && <p className="body-panel-empty">{t('panel.empty', { name: title })}</p>}
        {groups.map((group) => (
          <section key={group.module} className="body-group" aria-label={t(`timeline:modules.${group.module}`, { defaultValue: group.module })}>
            <h3 className="body-group-head">
              <span>{t(`timeline:modules.${group.module}`, { defaultValue: group.module })}</span>
              <Count count={group.entries.length} />
            </h3>
            <ul className="body-list">
              {group.entries.map((entry) => (
                <li key={entry.id}>
                  <button
                    type="button"
                    className="body-entry"
                    data-entry={entry.id}
                    aria-current={entry.id === selectedEntry ? 'true' : undefined}
                    onClick={() => onEntry(entry)}
                  >
                    <span className="body-entry-title">{entry.title}</span>
                    <span className="body-entry-meta">
                      <time dateTime={entry.at}>{when(entry)}</time>
                      {entry.summary && <span className="body-entry-summary">{entry.summary}</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
        <BodyMeasurements query={measurements} />
      </div>
      <footer className="body-panel-foot" hidden={!(region && links.region) && !links.timeline}>
        {region && links.region && (
          <>
            <Link className="body-link" to={links.region}>
              <span>{t('figure.regionAll', { label: regionName })}</span>
              <Count count={region.count} />
              <Icon name="chevron-right" />
            </Link>
            {region.wide > 0 && <p className="body-panel-note">{t('figure.regionWide', { count: region.wide, label: region.label })}</p>}
          </>
        )}
        {links.timeline && (
          <Link className="text-btn body-panel-timeline" to={links.timeline}>
            {t('panel.timeline')}
            <Icon name="external" />
          </Link>
        )}
      </footer>
    </aside>
  )
}
