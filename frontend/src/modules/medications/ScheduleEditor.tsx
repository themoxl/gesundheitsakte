/**
 * Dose schedule as prescribed (BMP style): morgens · mittags · abends · zur Nacht + unit, or free text.
 * Values stay as written ("1", "1/2", "0,5"). The editor never proposes values.
 */
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { DateInput, Field, Input, Select } from '@/core/ui'
import type { ScheduleInput } from './api'

export const UNIT_SUGGESTIONS = ['Stück', 'Tabletten', 'Kapseln', 'Hub', 'Tropfen', 'ml', 'IE', 'Beutel', 'Messlöffel']
const SLOTS = ['morning', 'midday', 'evening', 'night'] as const
const DOSE_PATTERN = '[0-9 ,./½¼¾⅓⅔⅛\\-]{0,16}'

export interface ScheduleValue {
  kind: 'structured' | 'text'
  morning: string
  midday: string
  evening: string
  night: string
  text: string
  unit: string
  weekday: string
  validFrom: string | null
}

export function emptySchedule(validFrom: string | null = null): ScheduleValue {
  return { kind: 'structured', morning: '', midday: '', evening: '', night: '', text: '', unit: 'Stück', weekday: '', validFrom }
}

export function scheduleFromRead(
  schedule: { kind: string; morning?: string | null; midday?: string | null; evening?: string | null; night?: string | null; text?: string | null; unit?: string | null; weekday?: number | null } | null | undefined,
  validFrom: string | null,
): ScheduleValue {
  if (!schedule) return emptySchedule(validFrom)
  return {
    kind: schedule.kind === 'text' ? 'text' : 'structured',
    morning: schedule.morning ?? '',
    midday: schedule.midday ?? '',
    evening: schedule.evening ?? '',
    night: schedule.night ?? '',
    text: schedule.text ?? '',
    unit: schedule.unit ?? '',
    weekday: schedule.weekday ? String(schedule.weekday) : '',
    validFrom,
  }
}

/** `null` when nothing was entered (no schedule). */
export function toScheduleInput(value: ScheduleValue): ScheduleInput | null {
  const clean = (v: string) => (v.trim() ? v.trim() : null)
  if (value.kind === 'text') {
    if (!value.text.trim()) return null
    return { kind: 'text', text: value.text.trim(), unit: clean(value.unit), validFrom: value.validFrom }
  }
  if (!SLOTS.some((slot) => value[slot].trim())) return null
  return {
    kind: 'structured',
    morning: clean(value.morning) ?? '0',
    midday: clean(value.midday) ?? '0',
    evening: clean(value.evening) ?? '0',
    night: clean(value.night) ?? '0',
    unit: clean(value.unit),
    weekday: value.weekday ? Number(value.weekday) : null,
    validFrom: value.validFrom,
  }
}

export function ScheduleEditor({
  value,
  onChange,
  showValidFrom = true,
}: {
  value: ScheduleValue
  onChange: (value: ScheduleValue) => void
  showValidFrom?: boolean
}) {
  const { t } = useTranslation('medications')
  const unitList = useId()
  const set = (patch: Partial<ScheduleValue>) => onChange({ ...value, ...patch })
  return (
    <fieldset className="med-schedule">
      <legend>{t('fields.schedule')}</legend>
      <div className="seg" role="group" aria-label={t('fields.schedule')}>
        <button type="button" aria-pressed={value.kind === 'structured'} onClick={() => set({ kind: 'structured' })}>
          {t('form.structured')}
        </button>
        <button type="button" aria-pressed={value.kind === 'text'} onClick={() => set({ kind: 'text' })}>
          {t('form.text')}
        </button>
      </div>
      {value.kind === 'structured' ? (
        <div className="med-slots">
          {SLOTS.map((slot) => (
            <Field key={slot} label={t(`fields.${slot}`)}>
              <Input
                value={value[slot]}
                inputMode="decimal"
                pattern={DOSE_PATTERN}
                placeholder="0"
                className="med-slot"
                onChange={(event) => set({ [slot]: event.target.value } as Partial<ScheduleValue>)}
              />
            </Field>
          ))}
        </div>
      ) : (
        <Field label={t('fields.scheduleText')}>
          <Input value={value.text} maxLength={300} onChange={(event) => set({ text: event.target.value })} />
        </Field>
      )}
      <div className="field-row">
        <Field label={t('fields.unit')}>
          <Input value={value.unit} list={unitList} maxLength={60} onChange={(event) => set({ unit: event.target.value })} />
        </Field>
        {value.kind === 'structured' && (
          <Field label={t('fields.weekday')}>
            <Select
              value={value.weekday}
              onChange={(event) => set({ weekday: event.target.value })}
              options={[
                { value: '', label: t('form.everyDay') },
                ...[1, 2, 3, 4, 5, 6, 7].map((d) => ({ value: String(d), label: t(`weekdays.${d}`) })),
              ]}
            />
          </Field>
        )}
      </div>
      <datalist id={unitList}>
        {UNIT_SUGGESTIONS.map((unit) => (
          <option key={unit} value={unit} />
        ))}
      </datalist>
      {showValidFrom && (
        <Field label={t('fields.validFrom')}>
          <DateInput value={value.validFrom} onValueChange={(validFrom) => set({ validFrom })} />
        </Field>
      )}
      <p className="muted tiny">{t('form.recordOnly')}</p>
    </fieldset>
  )
}
