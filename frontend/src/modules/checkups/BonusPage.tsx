/**
 * Zahn-Bonusheft (§55 SGB V): calendar years as a row of cells with symbol + text (never colour alone),
 * streak, computed subsidy level and the unverified 2027 change as a note ("ungeprüft", never applied).
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { useLayout } from '@/core/layout/LayoutProvider'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Field, Icon, KeyValue, LoadingLine, PersonBadge, Select } from '@/core/ui'
import { checkupKeys, getBonus, listEntries, listRules, type Bonus, type BonusYear, type CheckupEntry, type CheckupRule } from './api'
import { checkupError, entryLabel, formatPrecise, localized } from './shared'
import './checkups.css'

const SYMBOLS: Record<BonusYear['status'], string> = {
  done: '✓',
  gap: '○',
  tolerated_gap: '◐',
  exempt: '§',
  open: '…',
}

function halfText(year: BonusYear, t: (key: string) => string): string | null {
  if (year.mode !== 'half_year') return null
  const mark = (value: boolean | null) => (value ? '✓' : '○')
  return `${t('bonus.firstHalf')} ${mark(year.firstHalf)} · ${t('bonus.secondHalf')} ${mark(year.secondHalf)}`
}

function YearCell({ year, selected, onSelect }: { year: BonusYear; selected: boolean; onSelect: () => void }) {
  const { t } = useTranslation('checkups')
  const half = halfText(year, t)
  return (
    <li>
      <button
        type="button"
        className="chk-year"
        data-status={year.status}
        data-streak={year.inStreak ? 'true' : undefined}
        aria-pressed={selected}
        onClick={onSelect}
        title={half ?? undefined}
      >
        <span className="chk-year-num">{year.year}</span>
        <span className="chk-year-symbol" aria-hidden="true">
          {SYMBOLS[year.status]}
        </span>
        <span className="chk-year-text">{t(`bonus.status.${year.status}`)}</span>
        {half && <span className="chk-year-half">{half}</span>}
        {year.inStreak && <span className="sr-only">{t('bonus.inStreak')}</span>}
      </button>
    </li>
  )
}

function Summary({ bonus }: { bonus: Bonus }) {
  const { t } = useTranslation('checkups')
  return (
    <div className="chk-bonus-summary">
      <div className="card chk-stat">
        <span className="eyebrow">{t('bonus.streak')}</span>
        <strong className="num">{bonus.streakYears}</strong>
        <span className="small muted">
          {bonus.streakStart !== null && bonus.streakEnd !== null
            ? t('bonus.streakRange', { from: bonus.streakStart, to: bonus.streakEnd })
            : t('bonus.noStreak')}
        </span>
      </div>
      <div className="card chk-stat">
        <span className="eyebrow">{t('bonus.level')}</span>
        <strong className="num">{bonus.percent !== null ? `${bonus.percent} %` : '–'}</strong>
        <span className="small muted">
          {bonus.nextLevel && bonus.yearsToNextLevel !== null
            ? t('bonus.nextLevel', { percent: bonus.nextLevel.percent, count: bonus.yearsToNextLevel })
            : t('bonus.maxLevel')}
        </span>
      </div>
      <div className="card chk-stat">
        <span className="eyebrow">{t('bonus.tolerated')}</span>
        <strong className="num">{bonus.toleratedGapYear ?? '–'}</strong>
        <span className="small muted">{t('bonus.toleratedHint', { count: bonus.toleratedGaps })}</span>
      </div>
    </div>
  )
}

/** A bonus year is a calculated view: notes belong to an actual recorded checkup. */
function BonusNotes({ entries, rules, lang, canWrite }: { entries: CheckupEntry[]; rules: Map<string, CheckupRule>; lang: string; canWrite: boolean }) {
  const { t } = useTranslation('checkups')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const entry = entries.find((item) => item.id === selectedId) ?? entries[0]
  if (!entry) return <p className="muted small">{t('notes.onlyEntries')}</p>
  return (
    <div className="stack">
      <Field label={t('notes.bonusEntry')}>
        <Select value={entry.id} onChange={(event) => setSelectedId(event.target.value)} options={entries.map((item) => ({ value: item.id, label: `${formatPrecise(item.doneOn, item.precision)} · ${entryLabel(item, rules, lang)}` }))} />
      </Field>
      <NotesPanel key={entry.id} targetType="checkup_entry" targetId={entry.id} canWrite={canWrite} />
    </div>
  )
}

export default function BonusPage() {
  const { t, i18n } = useTranslation('checkups')
  const lang = i18n.language
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const navigate = useNavigate()
  const [selectedYear, setSelectedYear] = useState<number | null>(null)

  const bonus = useQuery({
    queryKey: checkupKeys.bonus(personId ?? ''),
    queryFn: () => getBonus(personId!),
    enabled: personId !== null,
  })
  const entries = useQuery({
    queryKey: checkupKeys.entries(personId ?? ''),
    queryFn: () => listEntries(personId!),
    enabled: personId !== null,
  })
  const rules = useQuery({ queryKey: checkupKeys.rules, queryFn: listRules })
  const ruleMap = useMemo(() => new Map((rules.data?.items ?? []).map((r) => [r.id, r])), [rules.data])

  useTheaContext({
    module: 'checkups',
    screen: 'bonus',
    personId,
    viewText: `${t('nav.title')} › ${t('bonus.title')}`,
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  const data = bonus.data
  const counted = new Set(data?.ruleIds ?? [])
  const yearEntries =
    selectedYear === null
      ? []
      : (entries.data?.items ?? []).filter((e) => e.ruleId && counted.has(e.ruleId) && e.doneOn.startsWith(String(selectedYear)))
  const year = data?.years.find((y) => y.year === selectedYear) ?? null
  const addDental = () => navigate('/checkups?new=1&rule=dental_adult')

  let body
  if (bonus.isPending) {
    body = <LoadingLine label={t('common:state.loading')} />
  } else if (bonus.error) {
    body = <EmptyState compact error icon="alert" title={checkupError(bonus.error, t)} />
  } else if (!data?.available) {
    body = <EmptyState compact icon="info" title={t('bonus.unavailable')} />
  } else {
    body = (
      <>
        {data.birthDateMissing && (
          <div className="note-strip warning" role="note">
            <Icon name="alert" />
            <p>{t('bonus.birthDateMissing')}</p>
          </div>
        )}
        <Summary bonus={data} />
        {data.years.length === 0 ? (
          <EmptyState
            compact
            icon="calendar"
            title={t('bonus.empty')}
            action={
              person.canWrite ? (
                <Button icon="plus" onClick={addDental}>
                  {t('page.addEntry')}
                </Button>
              ) : undefined
            }
          />
        ) : (
          <section aria-labelledby="chk-years-title" className="stack">
            <h2 id="chk-years-title">{t('bonus.years')}</h2>
            <ol className="chk-years">
              {data.years.map((y) => (
                <YearCell key={y.year} year={y} selected={selectedYear === y.year} onSelect={() => { setSelectedYear(y.year); openContext() }} />
              ))}
            </ol>
            <ul className="chk-legend small muted" aria-label={t('bonus.legend')}>
              {(Object.keys(SYMBOLS) as Array<BonusYear['status']>).map((status) => (
                <li key={status}>
                  <span aria-hidden="true">{SYMBOLS[status]}</span> {t(`bonus.status.${status}`)}
                </li>
              ))}
            </ul>
          </section>
        )}
        {data.unverifiedNotes.map((note, index) => (
          <div key={index} className="note-strip warning" role="note">
            <Icon name="alert" />
            <p>
              <strong>{t('bonus.unverified')}:</strong> {localized(note, lang)}
            </p>
          </div>
        ))}
        {data.notes && <p className="small muted chk-notes-text">{localized(data.notes, lang)}</p>}
      </>
    )
  }

  return (
    <Page
      title={t('bonus.title')}
      breadcrumb={
        <>
          <Link to="/checkups">{t('nav.title')}</Link> › {t('bonus.title')}
        </>
      }
      actions={
        <>
          <PersonBadge name={person.displayName} color={person.color} />
          {person.canWrite && (
            <Button variant="primary" icon="plus" onClick={addDental}>
              {t('page.addEntry')}
            </Button>
          )}
        </>
      }
    >
      <div className="chk-page stack">
        {body}
        <p className="muted tiny">{t('recordOnly')}</p>
      </div>
      <ContextPanel
        initiallyOpen={false}
        selectionKey={selectedYear}
        tabs={[
          {
            id: 'details',
            content: year ? (
              <div className="stack">
                <h3>{year.year}</h3>
                <KeyValue
                  items={[
                    [t('bonus.statusLabel'), `${SYMBOLS[year.status]} ${t(`bonus.status.${year.status}`)}`],
                    [t('bonus.mode'), t(`bonus.modes.${year.mode}`)],
                    [t('details.entries'), String(year.entryCount)],
                    ...(year.mode === 'half_year' ? ([[t('bonus.halves'), halfText(year, t)]] as Array<[string, string]>) : []),
                  ]}
                />
                {yearEntries.length > 0 && (
                  <ul className="list-plain small">
                    {yearEntries.map((e) => (
                      <li key={e.id}>
                        <Link to={`/checkups?entry=${e.id}`}>
                          {formatPrecise(e.doneOn, e.precision)} · {entryLabel(e, ruleMap, lang)}
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : (
              <p className="muted small">{t('bonus.selectYear')}</p>
            ),
          },
          {
            id: 'source',
            content: (
              <div className="stack">
                {data?.needsReview && <p className="small">{t('source.needsReview')}</p>}
                <ul className="list-plain">
                  {(data?.sources ?? []).map((source) => (
                    <li key={source.url}>
                      <a href={source.url} target="_blank" rel="noopener noreferrer">
                        <Icon name="external" /> {source.label}
                      </a>
                    </li>
                  ))}
                </ul>
                {data?.levels.length ? (
                  <KeyValue
                    items={data.levels.map((level) => [t('bonus.levelYears', { count: level.years }), `${level.percent} %`])}
                  />
                ) : null}
                {data?.exemptYears.length ? (
                  <p className="small muted">{t('bonus.exemptHint', { years: data.exemptYears.join(', ') })}</p>
                ) : null}
              </div>
            ),
          },
          { id: 'notes', content: selectedYear === null ? <p className="muted small">{t('bonus.selectYear')}</p> : <BonusNotes key={`${person.id}:${selectedYear}`} entries={yearEntries} rules={ruleMap} lang={lang} canWrite={person.canWrite ?? false} /> },
        ]}
      />
    </Page>
  )
}
