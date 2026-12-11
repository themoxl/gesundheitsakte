/**
 * The hearing values as one grid like the printed table: rows are frequencies, columns
 * "Rechts Luft · Links Luft · Rechts Knochen · Links Knochen"; TEOAE and the caloric test as two small sections
 * below, collapsed while empty. The caloric section follows its printed table: rows SPN, the four runs, "SD %" and
 * "RU", columns "Richtung · Schlagzahl · GLP · t", then the line "Spontannystagmus: …" and the medium.
 * Purely presentational: the page editor and the review queue keep the state. Cells from a photo carry the AI style
 * (`.field.is-ki`) until the person changes them; audiogram cells read off the printed chart (no number printed)
 * carry an extra "≈" and a note above the table asks to compare them with the photo. Enter moves to the next cell.
 */
import type { TFunction } from 'i18next'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, cx, Field, Icon, Input, Select, TextButton } from '@/core/ui'
import {
  AUDIOGRAM_COLUMNS,
  audiogramKey,
  CALORIC_COLUMNS,
  CALORIC_MEDIA,
  CALORIC_MEDIUM_KEY,
  CALORIC_RUNS,
  caloricKey,
  COMPARISON_COLUMNS,
  COMPARISON_ROWS,
  comparisonKey,
  EARS,
  parseFrequency,
  sectionOf,
  SPONTANEOUS_CONSIDERED_KEY,
  spontaneousKey,
  TEOAE_METRICS,
  teoaeKey,
  type CaloricColumn,
  type CellErrors,
  type CellValues,
  type Section,
} from './values'
import './hearing-editor.css'

export interface HearingGridProps {
  /** Prefix of the cell ids (`${idBase}-${key}`), so a parent can focus a cell. */
  idBase: string
  values: CellValues
  frequencies: number[]
  onValue: (key: string, value: string) => void
  /** Without it there is no "Frequenz hinzufügen". */
  onAddFrequency?: (frequencyHz: number) => void
  aiKeys?: ReadonlySet<string>
  /** Suggested audiogram cells read off the chart instead of a printed number (shown with "≈" until checked). */
  chartKeys?: ReadonlySet<string>
  errors?: CellErrors
  conflicts?: Record<string, string[]>
  disabled?: boolean
  readOnly?: boolean
  onCellFocus?: (key: string) => void
}

/**
 * Accessible name of a cell: "Rechtes Ohr, Luftleitung, 250 Hz", "Linkes Ohr, 44 °C, Schlagzahl",
 * "Seitendifferenz (%), GLP" (needs the `procedures` translator).
 */
export function cellLabel(key: string, t: TFunction): string {
  if (key === CALORIC_MEDIUM_KEY) return t('procedures:hearing.charts.medium')
  if (key === SPONTANEOUS_CONSIDERED_KEY) return t('procedures:hearing.charts.considered')
  const [section, a, b, c] = key.split('-')
  const ear = () => t(`procedures:hearing.ear.${a}`)
  if (section === 'audiogram') {
    return t('procedures:hearing.editor.audiogramValue', { ear: ear(), conduction: t(`procedures:hearing.conduction.${b}`), frequency: c })
  }
  if (section === 'teoae') return t('procedures:hearing.editor.earValue', { ear: ear(), measurement: t(`procedures:hearing.charts.${b}`) })
  if (a === 'spn') {
    return t('procedures:hearing.editor.rowValue', { row: t('procedures:hearing.charts.spontaneous'), measurement: t(`procedures:hearing.charts.${b}`) })
  }
  if (a === 'sd' || a === 'ru') {
    const row = t(`procedures:hearing.charts.${a === 'sd' ? 'sideDifference' : 'directionalPreponderance'}`)
    return t('procedures:hearing.editor.rowValue', { row, measurement: t(`procedures:hearing.grid.column.${b}`) })
  }
  return t('procedures:hearing.editor.caloricValue', { ear: ear(), temperature: b, measurement: t(`procedures:hearing.charts.${c ?? 'glp'}`) })
}

/** Direction cells take letters (R/L), all other cells numbers. */
const inputModeOf = (key: string) => (key.endsWith('-direction') ? 'text' : 'decimal')

const hasSection = (values: CellValues, section: Section) =>
  Object.entries(values).some(([key, value]) => sectionOf(key) === section && value.trim() !== '')

export function HearingGrid({
  idBase,
  values,
  frequencies,
  onValue,
  onAddFrequency,
  aiKeys,
  chartKeys,
  errors = {},
  conflicts = {},
  disabled,
  readOnly,
  onCellFocus,
}: HearingGridProps) {
  const { t } = useTranslation('procedures')
  const root = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(() => ({ teoae: hasSection(values, 'teoae'), caloric: hasSection(values, 'caloric') }))
  const [adding, setAdding] = useState(false)
  const [frequency, setFrequency] = useState('')
  const [invalidFrequency, setInvalidFrequency] = useState(false)
  const kiNoteId = `${idBase}-ki-note`
  const chartNoteId = `${idBase}-chart-note`
  const errorKeys = Object.keys(errors)
  const fromChart = (key: string) => (chartKeys?.has(key) ?? false) && (values[key] ?? '').trim() !== ''
  const chartCount = [...(chartKeys ?? [])].filter(fromChart).length

  // A section opens when values arrive in it (a suggestion loaded after the first render) ...
  const teoaeFilled = hasSection(values, 'teoae')
  const caloricFilled = hasSection(values, 'caloric')
  useEffect(() => {
    if (teoaeFilled || caloricFilled) {
      setOpen((current) => ({ teoae: current.teoae || teoaeFilled, caloric: current.caloric || caloricFilled }))
    }
  }, [teoaeFilled, caloricFilled])
  // ... and when it holds a marked value, so the person sees what to check.
  const errorSections = errorKeys.map(sectionOf).join(',')
  useEffect(() => {
    if (!errorSections) return
    setOpen((current) => ({
      teoae: current.teoae || errorSections.includes('teoae'),
      caloric: current.caloric || errorSections.includes('caloric'),
    }))
  }, [errorSections])


  const nextCell = (event: KeyboardEvent<HTMLInputElement | HTMLSelectElement>) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    const inputs = Array.from(root.current?.querySelectorAll<HTMLElement>('.proc-hearing-number, .proc-hearing-choice') ?? [])
      .filter((input) => !input.closest('details:not([open])'))
    inputs[inputs.indexOf(event.currentTarget) + 1]?.focus()
  }

  const describedBy = (key: string) =>
    [aiKeys?.has(key) && kiNoteId, fromChart(key) && chartNoteId, errors[key] && `${idBase}-invalid`, conflicts[key] && `${idBase}-${key}-conflict`]
      .filter(Boolean)
      .join(' ') || undefined

  /** Marker for a key the source printed with different values; `shown` are those values as the person reads them. */
  const conflictNote = (key: string, shown = conflicts[key]) => shown && (
    <span id={`${idBase}-${key}-conflict`} className="proc-hearing-conflict" title={t('hearing.grid.conflict', { values: shown.join(' / ') })}>
      <span aria-hidden="true">!</span>
      <span className="sr-only">{t('hearing.grid.conflict', { values: shown.join(' / ') })}</span>
    </span>
  )

  const cell = (key: string) => {
    const label = cellLabel(key, t)
    const ai = aiKeys?.has(key) ?? false
    const chart = fromChart(key)
    const conflict = conflicts[key]
    return (
      <div className={cx('field', 'proc-hearing-cell', ai && 'is-ki')} data-conflict={conflict ? 'true' : undefined} data-chart={chart ? 'true' : undefined}>
        <Input
          id={`${idBase}-${key}`}
          className="proc-hearing-number"
          type="text"
          inputMode={inputModeOf(key)}
          autoComplete="off"
          spellCheck={false}
          aria-label={label}
          aria-invalid={errors[key] ? true : undefined}
          aria-describedby={describedBy(key)}
          title={chart ? t('hearing.grid.chartCell') : undefined}
          value={values[key] ?? ''}
          disabled={disabled}
          readOnly={readOnly}
          onChange={(event) => onValue(key, event.target.value)}
          onFocus={() => onCellFocus?.(key)}
          onKeyDown={nextCell}
        />
        {chart && <span className="proc-hearing-chart-mark" aria-hidden="true">≈</span>}
        {conflictNote(key)}
      </div>
    )
  }

  /** A printed word instead of a number (medium, "berücksichtigt"): a small choice, empty = not printed. */
  const choice = (key: string, options: Array<{ value: string; label: string }>) => {
    const ai = aiKeys?.has(key) ?? false
    const conflict = conflicts[key]?.map((value) => options.find((option) => option.value === value)?.label ?? value)
    return (
      <div className={cx('field', 'proc-hearing-choice-field', ai && 'is-ki')} data-conflict={conflict ? 'true' : undefined}>
        <label htmlFor={`${idBase}-${key}`}>{cellLabel(key, t)}</label>
        <Select
          id={`${idBase}-${key}`}
          className="proc-hearing-choice"
          options={options}
          placeholder={t('hearing.grid.notPrinted')}
          aria-describedby={describedBy(key)}
          value={values[key] ?? ''}
          disabled={disabled || readOnly}
          onChange={(event) => onValue(key, event.target.value)}
          onFocus={() => onCellFocus?.(key)}
          onKeyDown={nextCell}
        />
        {conflictNote(key, conflict)}
      </div>
    )
  }

  const caloricCell = (key: string, column: CaloricColumn) => (
    <td key={column} className={column === 'direction' ? 'proc-hearing-direction' : undefined}>{cell(key)}</td>
  )

  const addFrequency = () => {
    const value = parseFrequency(frequency)
    if (value === null || frequencies.includes(value)) {
      setInvalidFrequency(true)
      return
    }
    onAddFrequency?.(value)
    setFrequency('')
    setInvalidFrequency(false)
    setAdding(false)
    // Focus the first cell of the new row once it is rendered.
    window.setTimeout(() => document.getElementById(`${idBase}-${audiogramKey('right', 'air', value)}`)?.focus(), 0)
  }

  const teoaeTable = (
    <table className="proc-hearing-grid proc-hearing-grid-small">
      <thead>
        <tr>
          <td />
          {EARS.map((ear) => (
            <th key={ear} scope="col">{t(`hearing.grid.ear.${ear}`)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {TEOAE_METRICS.map((metric) => (
          <tr key={metric}>
            <th scope="row">{t(`hearing.charts.${metric}`)}</th>
            {EARS.map((ear) => (
              <td key={ear}>
                {cell(teoaeKey(ear, metric))}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )

  // Rows and columns as printed: SPN, the runs ("LU 44° R" …), then "SD %" and "RU" under the number columns.
  const rowHead = (main: string, printed: string, ear?: string) => (
    <th scope="row" data-ear={ear}>
      <span>{main}</span> <span className="proc-hearing-row-sub">{printed}</span>
    </th>
  )
  const caloricTable = (
    <div className="proc-hearing-grid-wrap">
      <table className="proc-hearing-grid proc-hearing-grid-small proc-hearing-caloric">
        <caption className="sr-only">{t('hearing.charts.caloric')}</caption>
        <thead>
          <tr>
            <td className="proc-hearing-row-head" />
            {CALORIC_COLUMNS.map((column) => (
              <th key={column} scope="col" className={column === 'direction' ? 'proc-hearing-direction' : undefined}>
                <span>{t(`hearing.grid.column.${column}`)}</span>
                {(column === 'glp' || column === 'time') && <> <span className="proc-hearing-col-sub">{t(`hearing.grid.unit.${column}`)}</span></>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            {rowHead(t('hearing.grid.row.spontaneous'), t('hearing.grid.printed.spontaneous'))}
            {CALORIC_COLUMNS.map((column) => caloricCell(spontaneousKey(column), column))}
          </tr>
          {CALORIC_RUNS.map(({ ear, temperatureC }) => (
            <tr key={`${ear}-${temperatureC}`}>
              {rowHead(t('hearing.grid.temperature', { temperature: temperatureC }), t(`hearing.grid.ear.${ear}`), ear)}
              {CALORIC_COLUMNS.map((column) => caloricCell(caloricKey(ear, temperatureC, column), column))}
            </tr>
          ))}
          {COMPARISON_ROWS.map((row) => (
            <tr key={row} className="proc-hearing-caloric-sum">
              {rowHead(t(`hearing.grid.row.${row}`), t(`hearing.grid.printed.${row}`))}
              <td className="proc-hearing-direction" />
              {COMPARISON_COLUMNS.map((column) => caloricCell(comparisonKey(row, column), column))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
  const caloricChoices = (
    <div className="row wrap proc-hearing-caloric-choices">
      {choice(SPONTANEOUS_CONSIDERED_KEY, (['yes', 'no'] as const).map((value) => ({ value, label: t(`hearing.grid.considered.${value}`) })))}
      {choice(CALORIC_MEDIUM_KEY, CALORIC_MEDIA.map((medium) => ({ value: medium, label: t(`hearing.grid.medium.${medium}`) })))}
    </div>
  )

  const filled = (section: Section) => (section === 'teoae' ? teoaeFilled : section === 'caloric' ? caloricFilled : hasSection(values, section))

  return (
    <div className="stack proc-hearing-grid-root" ref={root}>
      <span id={kiNoteId} hidden>{t('hearing.grid.kiCell')}</span>
      <span id={chartNoteId} hidden>{t('hearing.grid.chartCell')}</span>
      <section className="proc-hearing-grid-section" aria-labelledby={`${idBase}-audiogram-title`}>
        <div className="row wrap proc-hearing-grid-head">
          <h3 id={`${idBase}-audiogram-title`}>{t('hearing.charts.audiogram')} <span className="muted small">dB HL</span></h3>
          <span className="tiny muted">{t('hearing.grid.emptyMeans')}</span>
        </div>
        {chartCount > 0 && (
          <p className="note-strip ki small proc-hearing-chart-note">
            <span className="proc-hearing-chart-sign" aria-hidden="true">≈</span>
            <span>{t('hearing.grid.chartNote', { count: chartCount })}</span>
          </p>
        )}
        <div className="proc-hearing-grid-wrap">
          <table className="proc-hearing-grid">
            <caption className="sr-only">{t('hearing.grid.caption')}</caption>
            <thead>
              <tr>
                <th scope="col" className="proc-hearing-freq">Hz</th>
                {AUDIOGRAM_COLUMNS.map(({ ear, conduction }) => (
                  <th key={`${ear}-${conduction}`} scope="col" data-ear={ear}>
                    <span>{t(`hearing.grid.ear.${ear}`)}</span> <span className="proc-hearing-col-sub">{t(`hearing.grid.conduction.${conduction}`)}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {frequencies.map((frequencyHz) => (
                <tr key={frequencyHz}>
                  <th scope="row" className="proc-hearing-freq">{frequencyHz}</th>
                  {AUDIOGRAM_COLUMNS.map(({ ear, conduction }) => (
                    <td key={`${ear}-${conduction}`}>
                      {cell(audiogramKey(ear, conduction, frequencyHz))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {onAddFrequency && !readOnly && (
          adding ? (
            <div className="row wrap proc-hearing-add-frequency">
              <Field label={t('hearing.editor.frequencyInput')} error={invalidFrequency ? t('hearing.editor.invalidFrequency') : undefined}>
                <Input
                  value={frequency}
                  disabled={disabled}
                  inputMode="numeric"
                  autoFocus
                  onChange={(event) => {
                    setFrequency(event.target.value)
                    setInvalidFrequency(false)
                  }}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      addFrequency()
                    } else if (event.key === 'Escape') {
                      event.preventDefault()
                      setAdding(false)
                    }
                  }}
                />
              </Field>
              <Button size="small" onClick={addFrequency} disabled={disabled || !frequency.trim()}>{t('hearing.editor.addFrequency')}</Button>
              <Button size="small" variant="ghost" onClick={() => setAdding(false)}>{t('common:actions.cancel')}</Button>
            </div>
          ) : (
            <TextButton className="small proc-hearing-more" disabled={disabled} onClick={() => setAdding(true)}>
              + {t('hearing.editor.addFrequency')}
            </TextButton>
          )
        )}
      </section>
      {(['teoae', 'caloric'] as const).map((section) => (
        <details
          key={section}
          className="proc-hearing-grid-section proc-hearing-fold"
          open={open[section]}
          onToggle={(event) => {
            const next = event.currentTarget.open
            setOpen((current) => (current[section] === next ? current : { ...current, [section]: next }))
          }}
        >
          <summary>
            <Icon name="chevron-right" className="icon proc-hearing-fold-icon" />
            <span className="proc-hearing-fold-title">{t(`hearing.charts.${section}`)}</span>
            {!filled(section) && <span className="tiny muted">{t('hearing.grid.notRecorded')}</span>}
          </summary>
          {section === 'teoae' ? teoaeTable : <div className="stack proc-hearing-fold-body">{caloricTable}{caloricChoices}</div>}
        </details>
      ))}
    </div>
  )
}
