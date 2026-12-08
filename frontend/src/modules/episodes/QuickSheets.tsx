/**
 * Quick capture sheets (phone PWA): "Fieber messen", "Gabe notieren", "Symptom". Two taps to save: the time
 * is prefilled with now, the entry attaches to the running episode. Without a running episode the fever sheet
 * starts one (title editable); administration/symptom can optionally start one or stay standalone.
 * Administrations are a record only – no dose or timing suggestions anywhere.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useActivePerson } from '@/core/persons/PersonProvider'
import type { QuickCaptureSheetProps } from '@/core/registry/types'
import { Button, Checkbox, cx, Field, Input, PersonBadge, Select, useToast } from '@/core/ui'
import {
  addAdministration,
  addSymptom,
  addTemperature,
  createEpisode,
  episodeError,
  episodeKeys,
  getActiveEpisode,
  getEpisodeDetail,
  getSymptomCatalog,
  invalidateEpisodes,
  listAdministrations,
  parseDecimal,
  TEMPERATURE_SITES,
  type Episode,
  type TemperatureSite,
} from './api'
import { LastAdministration } from './LastAdministration'
import { Sheet } from './Sheet'
import { formatDuration, fromLocalInput, toLocalInput, useNow } from './time'
import './episodes.css'

export interface EpisodeSheetProps extends QuickCaptureSheetProps {
  /** Preset episode (detail page); otherwise the running episode of the person is used. */
  episodeId?: string
}

function useTargetEpisode(personId: string, episodeId?: string) {
  const active = useQuery({
    queryKey: episodeKeys.active(personId),
    queryFn: () => getActiveEpisode(personId),
    enabled: !episodeId,
  })
  const detail = useQuery({
    queryKey: episodeKeys.detail(episodeId ?? ''),
    queryFn: () => getEpisodeDetail(episodeId!),
    enabled: Boolean(episodeId),
  })
  const episode: Episode | null = episodeId ? (detail.data?.episode ?? null) : (active.data ?? null)
  return { episode, detail: detail.data ?? null }
}

function SheetPerson({ personId }: { personId: string }) {
  const { persons } = useActivePerson()
  const person = persons.find((p) => p.id === personId)
  return person ? <PersonBadge name={person.displayName} color={person.color} /> : null
}

function EpisodeLine({ episode }: { episode: Episode }) {
  const { t } = useTranslation('episodes')
  const now = useNow()
  return (
    <p className="small epi-sheet-episode">
      {t('quick.episodeRunning', { title: episode.title, duration: formatDuration(now - new Date(episode.startedAt).getTime(), t) })}
    </p>
  )
}

/** Running episode, or a way to start one. `required` = the entry needs an episode (temperature). */
function EpisodeChoice({
  episode,
  required,
  startNew,
  onStartNew,
  title,
  onTitle,
}: {
  episode: Episode | null
  required: boolean
  startNew: boolean
  onStartNew: (value: boolean) => void
  title: string
  onTitle: (value: string) => void
}) {
  const { t } = useTranslation('episodes')
  if (episode) return <EpisodeLine episode={episode} />
  return (
    <div className="stack epi-sheet-episode">
      <p className="small muted">{t('quick.noEpisode')}</p>
      {!required && <Checkbox label={t('quick.startEpisode')} checked={startNew} onChange={(e) => onStartNew(e.target.checked)} />}
      {(required || startNew) && (
        <Field label={t('quick.newEpisodeTitle')}>
          <Input value={title} onChange={(e) => onTitle(e.target.value)} required maxLength={200} />
        </Field>
      )}
    </div>
  )
}

async function ensureEpisode(personId: string, episode: Episode | null, create: boolean, title: string, atIso: string) {
  if (episode) return episode.id
  if (!create) return null
  const created = await createEpisode({ personId, title: title.trim() || '–', startedAt: atIso })
  return created.id
}

function TimeField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation('episodes')
  return (
    <Field label={t('fields.time')}>
      <Input type="datetime-local" value={value} onChange={(e) => onChange(e.target.value)} required />
    </Field>
  )
}

function SaveButton({ busy }: { busy: boolean }) {
  const { t } = useTranslation('episodes')
  return (
    <Button type="submit" variant="primary" size="large" busy={busy} className="epi-save">
      {t('common:actions.save')}
    </Button>
  )
}

// --- Fieber messen ---------------------------------------------------------------------------------
export function FeverSheet({ personId, onClose, episodeId }: EpisodeSheetProps) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { episode } = useTargetEpisode(personId, episodeId)
  const [value, setValue] = useState('')
  const [site, setSite] = useState<TemperatureSite | ''>('')
  const [at, setAt] = useState(() => toLocalInput())
  const [title, setTitle] = useState(() => t('defaults.feverTitle'))
  const mutation = useMutation({
    mutationFn: async () => {
      const temperature = parseDecimal(value)
      const atIso = fromLocalInput(at)
      const target = await ensureEpisode(personId, episode, true, title, atIso)
      return addTemperature(target!, { value: temperature, at: atIso, site: site || null })
    },
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      toast(t('quick.saved'))
      onClose()
    },
  })
  return (
    <Sheet
      title={t('quick.fever')}
      onClose={onClose}
      onSubmit={() => mutation.mutate()}
      footer={<SaveButton busy={mutation.isPending} />}
    >
      <SheetPerson personId={personId} />
      <EpisodeChoice episode={episode} required startNew onStartNew={() => undefined} title={title} onTitle={setTitle} />
      <Field label={`${t('fields.temperature')} (°C)`}>
        <Input
          className="input-xl"
          inputMode="decimal"
          autoComplete="off"
          placeholder={t('quick.temperaturePlaceholder')}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          required
          autoFocus
        />
      </Field>
      <div className="field-row">
        <Field label={t('fields.site')}>
          <Select
            value={site}
            onChange={(e) => setSite(e.target.value as TemperatureSite | '')}
            placeholder={t('sites.none')}
            options={TEMPERATURE_SITES.map((s) => ({ value: s, label: t(`sites.${s}`) }))}
          />
        </Field>
        <TimeField value={at} onChange={setAt} />
      </div>
      {mutation.error && <p className="field-error" role="alert">{episodeError(mutation.error, t)}</p>}
    </Sheet>
  )
}

// --- Gabe notieren -------------------------------------------------------------------------------
export function AdministrationSheet({ personId, onClose, episodeId }: EpisodeSheetProps) {
  const { t } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { episode, detail } = useTargetEpisode(personId, episodeId)
  const previous = useQuery({ queryKey: episodeKeys.administrations(personId), queryFn: () => listAdministrations(personId) })
  const [label, setLabel] = useState('')
  const [dose, setDose] = useState('')
  const [at, setAt] = useState(() => toLocalInput())
  const [startNew, setStartNew] = useState(false)
  const [title, setTitle] = useState(() => t('defaults.episodeTitle'))
  const suggestions = Array.from(new Set((previous.data?.items ?? []).map((a) => a.medicationLabel))).slice(0, 12)
  const last = detail?.lastAdministration ?? (episode ? (previous.data?.items ?? []).find((a) => a.episodeId === episode.id) : undefined)
  const mutation = useMutation({
    mutationFn: async () => {
      const atIso = fromLocalInput(at)
      const target = await ensureEpisode(personId, episode, startNew, title, atIso)
      return addAdministration({
        personId,
        episodeId: target,
        at: atIso,
        medicationLabel: label.trim(),
        doseText: dose === '' ? null : dose, // exactly as entered
      })
    },
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      toast(t('quick.saved'))
      onClose()
    },
  })
  return (
    <Sheet
      title={t('quick.administration')}
      onClose={onClose}
      onSubmit={() => mutation.mutate()}
      footer={<SaveButton busy={mutation.isPending} />}
    >
      <SheetPerson personId={personId} />
      <EpisodeChoice episode={episode} required={false} startNew={startNew} onStartNew={setStartNew} title={title} onTitle={setTitle} />
      {episode && <LastAdministration last={last} running={episode.status === 'open'} className="small muted" />}
      <Field label={t('fields.medication')}>
        <Input
          list="epi-medication-suggestions"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder={t('quick.medicationPlaceholder')}
          required
          maxLength={200}
          autoFocus
        />
      </Field>
      <datalist id="epi-medication-suggestions">
        {suggestions.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
      <div className="field-row">
        <Field label={t('fields.dose')}>
          <Input value={dose} onChange={(e) => setDose(e.target.value)} placeholder={t('quick.dosePlaceholder')} maxLength={200} />
        </Field>
        <TimeField value={at} onChange={setAt} />
      </div>
      <p className="tiny muted">{t('detail.recordOnly')}</p>
      {mutation.error && <p className="field-error" role="alert">{episodeError(mutation.error, t)}</p>}
    </Sheet>
  )
}

// --- Symptom -------------------------------------------------------------------------------------
export function SymptomSheet({ personId, onClose, episodeId }: EpisodeSheetProps) {
  const { t, i18n } = useTranslation('episodes')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { episode } = useTargetEpisode(personId, episodeId)
  const catalog = useQuery({ queryKey: episodeKeys.catalog, queryFn: getSymptomCatalog, staleTime: Infinity })
  const [symptom, setSymptom] = useState<string>('')
  const [label, setLabel] = useState('')
  const [intensity, setIntensity] = useState<number | null>(null)
  const [at, setAt] = useState(() => toLocalInput())
  const [startNew, setStartNew] = useState(false)
  const [title, setTitle] = useState(() => t('defaults.episodeTitle'))
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const mutation = useMutation({
    mutationFn: async () => {
      const atIso = fromLocalInput(at)
      const target = await ensureEpisode(personId, episode, startNew, title, atIso)
      return addSymptom({ personId, episodeId: target, at: atIso, symptom, label: label.trim() || null, intensity })
    },
    onSuccess: async () => {
      await invalidateEpisodes(queryClient)
      toast(t('quick.saved'))
      onClose()
    },
  })
  return (
    <Sheet
      title={t('quick.symptom')}
      onClose={onClose}
      onSubmit={() => symptom && mutation.mutate()}
      footer={<SaveButton busy={mutation.isPending} />}
    >
      <SheetPerson personId={personId} />
      <EpisodeChoice episode={episode} required={false} startNew={startNew} onStartNew={setStartNew} title={title} onTitle={setTitle} />
      <fieldset className="plain-fieldset">
        <legend className="small">{t('quick.chooseSymptom')}</legend>
        <div className="epi-chips">
          {(Array.isArray(catalog.data) ? catalog.data : []).map((item) => (
            <button
              key={item.id}
              type="button"
              className={cx('status-chip', symptom === item.id && 'accent')}
              aria-pressed={symptom === item.id}
              onClick={() => setSymptom(item.id)}
            >
              {item.names[lang] ?? item.names.de ?? item.id}
            </button>
          ))}
        </div>
      </fieldset>
      {symptom === 'other' && (
        <Field label={t('fields.symptomLabel')}>
          <Input value={label} onChange={(e) => setLabel(e.target.value)} required maxLength={200} />
        </Field>
      )}
      <fieldset className="plain-fieldset">
        <legend className="small">{t('fields.intensity')}</legend>
        <div className="seg epi-intensity" role="group" aria-label={t('fields.intensity')}>
          {[0, 1, 2, 3].map((level) => (
            <button
              key={level}
              type="button"
              aria-pressed={intensity === level}
              onClick={() => setIntensity(intensity === level ? null : level)}
              title={t(`intensity.${level}`)}
            >
              {level}
            </button>
          ))}
        </div>
      </fieldset>
      <TimeField value={at} onChange={setAt} />
      {mutation.error && <p className="field-error" role="alert">{episodeError(mutation.error, t)}</p>}
    </Sheet>
  )
}
