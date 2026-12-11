/**
 * Quick capture sheets (phone PWA): Blutdruck (one panel: SYS/DIA/Puls), Gewicht, Temperatur, SpO₂, Puls.
 * Two taps to save: the time is "now" unless "Andere Zeit" is chosen. No thresholds, no classifications.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import { useTranslation } from 'react-i18next'
import { useActivePerson } from '@/core/persons/PersonProvider'
import type { QuickCaptureSheetProps } from '@/core/registry/types'
import { Button, Field, Input, PersonBadge, Select, useToast } from '@/core/ui'
import {
  createMeasurement,
  getOverview,
  invalidateVitals,
  parseDecimal,
  vitalsError,
  vitalsKeys,
  type VitalSlug,
} from './api'
import { formatAgo, fromLocalInput, measurementText, toLocalInput, TYPE_UNIT } from './format'
import { Sheet } from './Sheet'
import './vitals.css'

export const TEMPERATURE_SITES = ['ear', 'forehead', 'oral', 'axillary', 'rectal'] as const

function SheetPerson({ personId }: { personId: string }) {
  const { persons } = useActivePerson()
  const person = persons.find((p) => p.id === personId)
  return person ? <PersonBadge name={person.displayName} color={person.color} /> : null
}

function LastValue({ personId, slug }: { personId: string; slug: VitalSlug }) {
  const { t } = useTranslation('vitals')
  const overview = useQuery({ queryKey: vitalsKeys.overview(personId), queryFn: () => getOverview(personId) })
  const latest = Array.isArray(overview.data) ? overview.data.find((o) => o.type === slug)?.latest : null
  if (!latest) return null
  return (
    <p className="small muted vit-last">
      {t('quick.last', { value: measurementText(latest, t), ago: formatAgo(latest.at, t) })}
    </p>
  )
}

/** "Jetzt" or a custom local time. */
function TimeChoice({ custom, value, onCustom, onValue }: { custom: boolean; value: string; onCustom: (v: boolean) => void; onValue: (v: string) => void }) {
  const { t } = useTranslation('vitals')
  return (
    <div className="stack vit-time">
      <div className="seg" role="group" aria-label={t('quick.timeChoice')}>
        <button type="button" aria-pressed={!custom} onClick={() => onCustom(false)}>
          {t('quick.now')}
        </button>
        <button
          type="button"
          aria-pressed={custom}
          onClick={() => {
            onValue(toLocalInput())
            onCustom(true)
          }}
        >
          {t('quick.otherTime')}
        </button>
      </div>
      {custom && (
        <Field label={t('fields.at')}>
          <Input type="datetime-local" value={value} max={toLocalInput()} onChange={(e) => onValue(e.target.value)} required />
        </Field>
      )}
    </div>
  )
}

function useSave(onClose: () => void) {
  const { t } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: createMeasurement,
    onSuccess: async (measurement) => {
      await invalidateVitals(queryClient)
      toast(t('quick.saved', { value: measurementText(measurement, t) }))
      onClose()
    },
  })
}

export function BloodPressureSheet({ personId, onClose }: QuickCaptureSheetProps) {
  const { t } = useTranslation('vitals')
  const [sys, setSys] = useState('')
  const [dia, setDia] = useState('')
  const [pulse, setPulse] = useState('')
  const [note, setNote] = useState('')
  const [custom, setCustom] = useState(false)
  const [at, setAt] = useState(toLocalInput())
  const [error, setError] = useState<string | null>(null)
  const save = useSave(onClose)

  const submit = () => {
    const systolic = parseDecimal(sys)
    const diastolic = parseDecimal(dia)
    const heart = parseDecimal(pulse)
    if (systolic === null || diastolic === null) return setError(t('quick.bpRequired'))
    if ([systolic, diastolic, heart].some((v) => Number.isNaN(v))) return setError(t('quick.invalidNumber'))
    setError(null)
    save.mutate({
      personId,
      type: 'bp',
      at: custom ? fromLocalInput(at) : new Date().toISOString(),
      values: heart === null ? { systolic, diastolic } : { systolic, diastolic, pulse: heart },
      note: note.trim() || null,
    })
  }

  return (
    <Sheet
      title={t('quick.bp')}
      onClose={onClose}
      onSubmit={submit}
      footer={
        <Button type="submit" variant="primary" size="large" className="vit-save" busy={save.isPending}>
          {t('common:actions.save')}
        </Button>
      }
    >
      <SheetPerson personId={personId} />
      <LastValue personId={personId} slug="bp" />
      <div className="vit-bp-inputs">
        <Field label={t('components.systolic')}>
          <Input className="input-xl" inputMode="numeric" autoComplete="off" value={sys} onChange={(e) => setSys(e.target.value)} autoFocus />
        </Field>
        <span className="vit-bp-slash" aria-hidden="true">
          /
        </span>
        <Field label={t('components.diastolic')}>
          <Input className="input-xl" inputMode="numeric" autoComplete="off" value={dia} onChange={(e) => setDia(e.target.value)} />
        </Field>
      </div>
      <p className="tiny muted">{t('quick.unit', { unit: TYPE_UNIT.bp })}</p>
      <Field label={t('components.pulseOptional')}>
        <Input inputMode="numeric" autoComplete="off" value={pulse} onChange={(e) => setPulse(e.target.value)} />
      </Field>
      <TimeChoice custom={custom} value={at} onCustom={setCustom} onValue={setAt} />
      <Field label={t('fields.noteOptional')}>
        <Input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      </Field>
      {(error || save.error) && (
        <p className="field-error" role="alert">
          {error ?? vitalsError(save.error, t)}
        </p>
      )}
    </Sheet>
  )
}

interface SingleConfig {
  slug: VitalSlug
  titleKey: string
  inputMode: 'numeric' | 'decimal'
  sites?: boolean
}

function makeSingleSheet(config: SingleConfig): ComponentType<QuickCaptureSheetProps> {
  function SingleValueSheet({ personId, onClose }: QuickCaptureSheetProps) {
    const { t } = useTranslation('vitals')
    const [value, setValue] = useState('')
    const [site, setSite] = useState('')
    const [note, setNote] = useState('')
    const [custom, setCustom] = useState(false)
    const [at, setAt] = useState(toLocalInput())
    const [error, setError] = useState<string | null>(null)
    const save = useSave(onClose)
    const submit = () => {
      const number = parseDecimal(value)
      if (number === null) return setError(t('quick.valueRequired'))
      if (Number.isNaN(number)) return setError(t('quick.invalidNumber'))
      setError(null)
      save.mutate({
        personId,
        type: config.slug,
        at: custom ? fromLocalInput(at) : new Date().toISOString(),
        values: { value: number },
        context: config.sites && site ? { site } : null,
        note: note.trim() || null,
      })
    }
    return (
      <Sheet
        title={t(config.titleKey)}
        onClose={onClose}
        onSubmit={submit}
        footer={
          <Button type="submit" variant="primary" size="large" className="vit-save" busy={save.isPending}>
            {t('common:actions.save')}
          </Button>
        }
      >
        <SheetPerson personId={personId} />
        <LastValue personId={personId} slug={config.slug} />
        <Field label={`${t(`types.${config.slug}`)} (${TYPE_UNIT[config.slug]})`}>
          <Input className="input-xl" inputMode={config.inputMode} autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} autoFocus />
        </Field>
        {config.sites && (
          <Field label={t('fields.siteOptional')}>
            <Select
              value={site}
              onChange={(e) => setSite(e.target.value)}
              placeholder={t('fields.siteNone')}
              options={TEMPERATURE_SITES.map((s) => ({ value: s, label: t(`sites.${s}`) }))}
            />
          </Field>
        )}
        <TimeChoice custom={custom} value={at} onCustom={setCustom} onValue={setAt} />
        <Field label={t('fields.noteOptional')}>
          <Input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {(error || save.error) && (
          <p className="field-error" role="alert">
            {error ?? vitalsError(save.error, t)}
          </p>
        )}
      </Sheet>
    )
  }
  SingleValueSheet.displayName = `SingleValueSheet(${config.slug})`
  return SingleValueSheet
}

export const WeightSheet = makeSingleSheet({ slug: 'weight', titleKey: 'quick.weight', inputMode: 'decimal' })
export const TemperatureSheet = makeSingleSheet({ slug: 'temperature', titleKey: 'quick.temperature', inputMode: 'decimal', sites: true })
export const Spo2Sheet = makeSingleSheet({ slug: 'spo2', titleKey: 'quick.spo2', inputMode: 'numeric' })
export const PulseSheet = makeSingleSheet({ slug: 'pulse', titleKey: 'quick.pulse', inputMode: 'numeric' })
const RestingPulseSheet = makeSingleSheet({ slug: 'resting_pulse', titleKey: 'types.resting_pulse', inputMode: 'numeric' })
const RespiratorySheet = makeSingleSheet({ slug: 'respiratory_rate', titleKey: 'types.respiratory_rate', inputMode: 'numeric' })
const HeightSheet = makeSingleSheet({ slug: 'height', titleKey: 'types.height', inputMode: 'decimal' })
const BmiSheet = makeSingleSheet({ slug: 'bmi', titleKey: 'types.bmi', inputMode: 'decimal' })

/** Capture sheet per type (type pages, overview). */
export const SHEETS: Record<VitalSlug, ComponentType<QuickCaptureSheetProps>> = {
  bp: BloodPressureSheet,
  pulse: PulseSheet,
  resting_pulse: RestingPulseSheet,
  temperature: TemperatureSheet,
  weight: WeightSheet,
  spo2: Spo2Sheet,
  respiratory_rate: RespiratorySheet,
  height: HeightSheet,
  bmi: BmiSheet,
}
