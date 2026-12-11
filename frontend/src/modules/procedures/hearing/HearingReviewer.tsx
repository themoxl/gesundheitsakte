/**
 * Review component for captures of kind `procedures.hearing` in "Erfassen & Prüfen" (source left, this right).
 * Same grid as the hearing page; the payload stays snake_case. Values from the photo are violet dashed until the
 * person changes or confirms them; audiogram values read off the chart (nothing printed) carry an extra mark and keep
 * `from_chart` in the payload until changed. A cell that is not a number keeps its text so saving fails visibly
 * instead of dropping the value. Enter alone never confirms the capture (it moves to the next cell).
 */
import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCaptureReview } from '@/core/capture/ReviewContext'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, DateInput, Field, Input } from '@/core/ui'
import { cellLabel, HearingGrid } from './HearingGrid'
import type { HearingPayload } from './types'
import { cellsFromPayload, chartKeysOf, collect, keyForPointer, payloadFromCells, pointerForKey, type CellModel } from './values'

export function HearingReviewer(props: CaptureReviewerProps) {
  // One state per capture: the review page keeps this component mounted while moving through the queue.
  return <HearingReviewerFor key={props.captureId} {...props} />
}

function HearingReviewerFor({ payload, checks, onChange, confirmed, readOnly, onFocusPointer }: CaptureReviewerProps) {
  const { t } = useTranslation('procedures')
  const review = useCaptureReview()
  const id = useId()
  const hearing = payload as HearingPayload
  const emitted = useRef<Record<string, unknown> | null>(null)
  const [model, setModel] = useState<CellModel>(() => cellsFromPayload(hearing))
  const [edited, setEdited] = useState<ReadonlySet<string>>(new Set())

  // A payload from outside (reloaded after saving): show it as the server normalised it.
  useEffect(() => {
    if (payload === emitted.current) return
    setModel(cellsFromPayload(payload as HearingPayload))
  }, [payload])

  // Outside the review page (tests, previews) every value of this AI-only kind counts as a suggestion.
  const aiExtracted = review.captureId ? review.aiExtracted : true
  const confirmedKeys = new Set((confirmed ?? []).map((pointer) => keyForPointer(hearing, pointer) ?? pointer))
  const isAi = (key: string) => aiExtracted && !readOnly && !edited.has(key) && !confirmedKeys.has(key)
  const aiKeys = new Set(Object.keys(model.values).filter((key) => model.values[key].trim() !== '' && isAi(key)))
  // Read off the chart and not changed here: keeps `from_chart`; marked while it is still an unchecked suggestion.
  const chartKeys = new Set([...chartKeysOf(hearing)].filter((key) => !edited.has(key)))
  const chartShown = new Set([...chartKeys].filter((key) => aiKeys.has(key)))
  const { errors } = collect(model.values, model.frequencies)
  const base = { performed_on: hearing.performed_on ?? null, provider_name: hearing.provider_name ?? null }

  const emit = (next: HearingPayload) => {
    const record = next as Record<string, unknown>
    emitted.current = record
    onChange(record)
  }
  const touch = (key: string) => setEdited((current) => (current.has(key) ? current : new Set(current).add(key)))

  const setCell = (key: string, value: string) => {
    const values = { ...model.values, [key]: value }
    const conflicts = { ...model.conflicts }
    delete conflicts[key]
    setModel({ ...model, values, conflicts })
    touch(key)
    const next = payloadFromCells(values, model.frequencies, base, new Set([...chartKeys].filter((chartKey) => chartKey !== key)))
    emit(next)
    const pointer = pointerForKey(next, key)
    if (pointer) review.edited(pointer)
  }

  const itemChecks = checks.filter((check) => {
    if (!check.item || check.status === 'ok' || check.rule === 'unique' || check.item === '/performed_on') return false
    const key = keyForPointer(hearing, check.item)
    return !key || !edited.has(key)
  })
  const dateChecks = checks.filter((check) => check.item === '/performed_on' && check.status !== 'ok')
  const metaAi = (field: 'performed_on' | 'provider_name') => aiExtracted && !readOnly && Boolean(hearing[field]) && !edited.has(field) && !confirmedKeys.has(`/${field}`)
  const setMeta = (field: 'performed_on' | 'provider_name', value: string | null) => {
    touch(field)
    emit({ ...payloadFromCells(model.values, model.frequencies, base, chartKeys), [field]: value })
    review.edited(`/${field}`)
  }

  return (
    <div className="stack proc-hearing-reviewer">
      <p className="note-strip ki small">{t('reviewer.hearingHint')}</p>
      <div className="field-row">
        <Field label={t('hearing.review.date')} ki={metaAi('performed_on')}>
          <DateInput value={hearing.performed_on ?? null} readOnly={readOnly} onValueChange={(value) => setMeta('performed_on', value)} />
        </Field>
        <Field label={t('hearing.review.practice')} ki={metaAi('provider_name')}>
          <Input value={hearing.provider_name ?? ''} readOnly={readOnly} onChange={(event) => setMeta('provider_name', event.target.value.trim() ? event.target.value : null)} />
        </Field>
      </div>
      {dateChecks.map((check) => (
        <Badge key={check.rule} tone="warn">{check.message}</Badge>
      ))}
      <HearingGrid
        idBase={id}
        values={model.values}
        frequencies={model.frequencies}
        aiKeys={aiKeys}
        chartKeys={chartShown}
        errors={errors}
        conflicts={model.conflicts}
        readOnly={readOnly}
        onValue={setCell}
        onAddFrequency={(frequencyHz) => setModel({ ...model, frequencies: [...model.frequencies, frequencyHz].sort((a, b) => a - b) })}
        onCellFocus={(key) => {
          const pointer = pointerForKey(hearing, key)
          if (pointer) onFocusPointer?.(pointer)
        }}
      />
      {Object.keys(errors).length > 0 && <p id={`${id}-invalid`} className="field-error" role="alert">{t('hearing.editor.invalidNumber')}</p>}
      {itemChecks.length > 0 && (
        <ul className="list-plain stack proc-hearing-checks">
          {itemChecks.map((check, index) => {
            const key = keyForPointer(hearing, check.item!)
            return (
              <li key={`${check.item}-${check.rule}-${index}`}>
                <Badge tone="warn">
                  {check.status === 'fail' && <span aria-hidden="true">! </span>}
                  {key ? `${cellLabel(key, t)}: ` : ''}{check.message}
                </Badge>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
