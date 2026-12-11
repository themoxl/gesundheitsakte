/**
 * Index by target disease (`GET /overview`): doses, last dose and the status of every catalog
 * rule that applies. Status comes only from the catalog (STIKO, with source) - no personal recommendation.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import { Icon } from '@/core/ui'
import { localName, UNASSIGNED, type Overview, type TargetStatus } from './api'
import { RuleLine } from './RuleStatus'

function DiseaseCard({
  target,
  selected,
  selectedEntryId,
  onSelect,
  onSelectEntry,
}: {
  target: TargetStatus
  selected: boolean
  selectedEntryId: string | null
  onSelect: () => void
  onSelectEntry: (id: string) => void
}) {
  const { t, i18n } = useTranslation('immunizations')
  const [open, setOpen] = useState(false)
  const name = localName(target.names, i18n.language)
  const unassigned = target.targetId === UNASSIGNED
  const listId = `imm-doses-${target.targetId}`
  return (
    <section className="imm-disease" aria-label={name} data-selected={selected || undefined}>
      <div className="imm-disease-head">
        <button type="button" className="text-btn imm-disease-name" aria-pressed={selected} onClick={() => {
          setOpen(target.doses.length > 0)
          onSelect()
        }}>
          {name}
        </button>
        <span className="small muted imm-disease-meta">
          {target.doses.length > 0 ? t('disease.doses', { count: target.doses.length }) : t('disease.noEntry')}
          {target.lastDoseOn && <> · {t('disease.last', { date: formatDate(target.lastDoseOn) })}</>}
        </span>
      </div>
      {unassigned && <p className="small muted">{t('disease.unassignedHint')}</p>}
      {target.rules.length > 0 && (
        <div className="imm-rules">
          {target.rules.map((rule) => (
            <RuleLine key={rule.ruleId} rule={rule} />
          ))}
        </div>
      )}
      {!unassigned && target.rules.length === 0 && <p className="tiny muted">{t('disease.noRule')}</p>}
      {target.doses.length > 0 && (
        <>
          <button
            type="button"
            className="text-btn small imm-toggle"
            aria-expanded={open}
            aria-controls={listId}
            onClick={() => setOpen(!open)}
          >
            <Icon name={open ? 'chevron-down' : 'chevron-right'} />
            {open ? t('disease.hideDoses') : t('disease.showDoses', { count: target.doses.length })}
          </button>
          <ol id={listId} className="imm-doses" aria-label={t('disease.timeline')} hidden={!open}>
            {[...target.doses].sort((a, b) => b.administeredOn.localeCompare(a.administeredOn)).map((dose) => (
              <li key={dose.id}>
                <button
                  type="button"
                  className="imm-dose"
                  aria-pressed={selectedEntryId === dose.id}
                  onClick={() => onSelectEntry(dose.id)}
                >
                  <time className="num imm-dose-date" dateTime={dose.administeredOn}>{formatDate(dose.administeredOn)}</time>
                  <strong className="imm-dose-name">{dose.vaccineName}</strong>
                  {dose.doseNumber !== null && <span className="tiny muted">{t('fields.doseShort', { n: dose.doseNumber })}</span>}
                </button>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}

export function DiseaseView({
  overview,
  targets,
  selectedTargetId,
  selectedEntryId,
  onSelectTarget,
  onSelectEntry,
}: {
  overview: Overview
  targets: TargetStatus[]
  selectedTargetId: string | null
  selectedEntryId: string | null
  onSelectTarget: (id: string) => void
  onSelectEntry: (id: string) => void
}) {
  const { t } = useTranslation('immunizations')
  return (
    <div className="stack imm-disease-view">
      {!overview.catalogLoaded && (
        <div className="note-strip warning" role="status">
          <Icon name="info" />
          <p>{t('banner.catalog')}</p>
        </div>
      )}
      {overview.catalogLoaded && !overview.birthDateKnown && (
        <div className="note-strip warning" role="status">
          <Icon name="info" />
          <p>{t('banner.birthDate')}</p>
        </div>
      )}
      <p className="tiny muted imm-explain">{t('banner.explain')}</p>
      {targets.length === 0 ? (
        <p className="muted small">{t('disease.none')}</p>
      ) : (
        <div className="imm-diseases">
          {targets.map((target) => (
            <DiseaseCard
              key={target.targetId}
              target={target}
              selected={selectedTargetId === target.targetId}
              selectedEntryId={selectedEntryId}
              onSelect={() => onSelectTarget(target.targetId)}
              onSelectEntry={onSelectEntry}
            />
          ))}
        </div>
      )}
    </div>
  )
}
