/**
 * Editor form around the grid on the hearing page: manual entry ("Speichern") and the review of a suggestion read
 * from a photo ("Übernehmen"). Keeps the cell texts, validates ranges on submit (as the backend) and focuses the
 * first value to check. A changed cell loses the AI style (and the mark of a value read off the chart).
 */
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, type IconName } from '@/core/ui'
import { HearingGrid } from './HearingGrid'
import type { HearingMeasurements } from './types'
import { collect, type CellErrors, type CellModel } from './values'

interface HearingEditorProps {
  label: string
  initial: CellModel
  /** Cells that came from a photo (AI style until changed). */
  aiKeys?: Iterable<string>
  /** Of those, the audiogram cells read off the printed chart (marked until changed). */
  chartKeys?: Iterable<string>
  /** Mark out-of-range values right away (a suggestion), not only on submit. */
  validateInitially?: boolean
  intro?: ReactNode
  busy: boolean
  error?: string
  submitLabel: string
  submitIcon?: IconName
  /** `chartKeys`: the cells that still hold the value read off the chart. */
  onSubmit: (values: HearingMeasurements, chartKeys: ReadonlySet<string>) => void
  /** Buttons next to the submit button (cancel, discard). */
  secondary: ReactNode
  onDirtyChange?: (dirty: boolean) => void
}

export function HearingEditor({
  label,
  initial,
  aiKeys,
  chartKeys,
  validateInitially,
  intro,
  busy,
  error,
  submitLabel,
  submitIcon,
  onSubmit,
  secondary,
  onDirtyChange,
}: HearingEditorProps) {
  const { t } = useTranslation('procedures')
  const id = useId()
  const [values, setValues] = useState(initial.values)
  const [frequencies, setFrequencies] = useState(initial.frequencies)
  const [ai, setAi] = useState<ReadonlySet<string>>(() => new Set(aiKeys))
  const [chart, setChart] = useState<ReadonlySet<string>>(() => new Set(chartKeys))
  const [errors, setErrors] = useState<CellErrors>(() => (validateInitially ? collect(initial.values, initial.frequencies).errors : {}))
  const [tooMany, setTooMany] = useState(false)
  const [dirty, setDirty] = useState(false)

  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  const form = useRef<HTMLFormElement>(null)
  // After the render that marks the cells (and opens their section): the first marked cell in screen order.
  const focusLater = (selector: string) =>
    window.setTimeout(() => form.current?.querySelector<HTMLElement>(selector)?.focus(), 0)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const result = collect(values, frequencies)
    setErrors(result.errors)
    setTooMany(result.tooMany)
    if (Object.keys(result.errors).length > 0) focusLater('.proc-hearing-number[aria-invalid="true"]')
    else if (result.tooMany) focusLater(`[id="${id}-points-error"]`)
    else onSubmit(result.measurements, chart)
  }

  const errorCount = Object.keys(errors).length
  return (
    <form ref={form} className="stack proc-hearing-editor" onSubmit={submit} aria-label={label} noValidate>
      {intro}
      <HearingGrid
        idBase={id}
        values={values}
        frequencies={frequencies}
        aiKeys={ai}
        chartKeys={chart.size > 0 ? new Set([...chart].filter((key) => ai.has(key))) : undefined}
        errors={errors}
        conflicts={initial.conflicts}
        disabled={busy}
        onValue={(key, value) => {
          setValues((current) => ({ ...current, [key]: value }))
          setDirty(true)
          if (ai.has(key)) {
            const next = new Set(ai)
            next.delete(key)
            setAi(next)
          }
          if (chart.has(key)) {
            const next = new Set(chart)
            next.delete(key)
            setChart(next)
          }
          if (errors[key]) {
            const next = { ...errors }
            delete next[key]
            setErrors(next)
          }
        }}
        onAddFrequency={(frequencyHz) => {
          setFrequencies((current) => [...current, frequencyHz].sort((a, b) => a - b))
          setDirty(true)
        }}
      />
      {errorCount > 0 && <p id={`${id}-invalid`} className="field-error" role="alert">{t('hearing.editor.invalidNumber')}</p>}
      {tooMany && <p id={`${id}-points-error`} tabIndex={-1} className="field-error" role="alert">{t('hearing.editor.tooManyPoints')}</p>}
      {error && <p className="field-error" role="alert">{error}</p>}
      <div className="row wrap proc-hearing-editor-actions">
        <Button type="submit" variant="primary" icon={submitIcon} busy={busy}>{submitLabel}</Button>
        {secondary}
      </div>
    </form>
  )
}
