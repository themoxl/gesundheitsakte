import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { EmptyState, Icon } from '@/core/ui'
import type { Immunization } from './api'

/** The recorded vaccinations, in date order from the API, independent of catalog rules. */
export function VaccinationRecord({
  rows,
  total,
  selectedEntryId,
  onSelectEntry,
  firstEntryAction,
}: {
  rows: Immunization[]
  total: number
  selectedEntryId: string | null
  onSelectEntry: (id: string) => void
  firstEntryAction?: ReactNode
}) {
  const { t } = useTranslation('immunizations')
  const years = new Map<string, Immunization[]>()
  for (const entry of rows) {
    const year = entry.administeredOn.slice(0, 4)
    const group = years.get(year)
    if (group) group.push(entry)
    else years.set(year, [entry])
  }

  return (
    <section className="imm-record" aria-labelledby="imm-record-title">
      <header className="imm-record-cover">
        <span className="imm-record-mark"><Icon name="shield" /></span>
        <h2 id="imm-record-title">{t('view.entries')}</h2>
        <span className="imm-record-count" aria-live="polite">
          {rows.length === total ? t('record.count', { count: total }) : t('record.filteredCount', { shown: rows.length, total })}
        </span>
      </header>
      {total === 0 && (
        <EmptyState icon="shield" title={t('empty.title')} text={t('empty.text')} action={firstEntryAction} />
      )}
      {total > 0 && rows.length === 0 && <EmptyState compact icon="filter" title={t('empty.noResults')} />}
      {[...years].map(([year, entries]) => (
        <section key={year} className="imm-record-year" aria-labelledby={`imm-year-${year}`}>
          <h3 id={`imm-year-${year}`} className="imm-record-year-title">{year}</h3>
          <ol className="imm-record-list">
            {entries.map((entry) => {
              const provider = entry.providerName ?? entry.providerText
              return (
                <li key={entry.id}>
                  <button
                    type="button"
                    className="imm-record-entry"
                    aria-pressed={selectedEntryId === entry.id}
                    onClick={() => onSelectEntry(entry.id)}
                  >
                    <span className="imm-record-date">
                      <span className="imm-record-label">{t('fields.administeredOn')}</span>
                      <time dateTime={entry.administeredOn}>{formatDate(entry.administeredOn)}</time>
                    </span>
                    <span className="imm-record-sticker">
                      <span className="imm-record-label">{t('fields.vaccineName')}</span>
                      <strong>{entry.vaccineName}</strong>
                      {entry.batch && (
                        <span className="imm-record-batch">
                          <span>{t('record.batch')}</span> <span className="mono">{entry.batch}</span>
                        </span>
                      )}
                      {entry.doseNumber !== null && <span className="small">{t('fields.doseShort', { n: entry.doseNumber })}</span>}
                    </span>
                    <span className="imm-record-meta">
                      <span className="imm-record-label">{t('fields.targets')}</span>
                      {entry.targetNames.length > 0 ? (
                        <span>{entry.targetNames.join(', ')}</span>
                      ) : (
                        <span className="muted">{t('record.unassigned')}</span>
                      )}
                      {provider && <span className="imm-record-extra"><Icon name="building" />{provider}</span>}
                      {entry.sources.length > 0 && (
                        <span className="imm-record-extra"><Icon name="document" />{t('record.evidence', { count: entry.sources.length })}</span>
                      )}
                    </span>
                    <Icon name="chevron-right" className="imm-record-chevron" />
                  </button>
                </li>
              )
            })}
          </ol>
        </section>
      ))}
    </section>
  )
}
