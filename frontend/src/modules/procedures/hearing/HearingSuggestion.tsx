/**
 * A suggestion read from a photo, reviewed next to that photo: the cells from the photo are violet dashed until the
 * person changes them; audiogram values read off the chart (nothing printed) carry an extra mark. "Übernehmen" saves
 * the (edited) payload, unchanged chart values still marked `from_chart`, and applies it; "Verwerfen" discards it.
 * Nothing is written before one of the two clicks.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { applyCapture, discardCapture, savePayload, type Capture } from '@/core/capture/api'
import { formatDate } from '@/core/format'
import { Button, Icon, TextButton, useToast } from '@/core/ui'
import { procedureKeys, updateProcedure, type Procedure } from '../api'
import { HearingEditor } from './HearingEditor'
import type { HearingPayload } from './types'
import { cellsFromPayload, chartKeysOf, keyForPointer, payloadFromMeasurements } from './values'

interface HearingSuggestionProps {
  capture: Capture
  procedure: Procedure
  /** Number of the photo in the strip ("Foto 2"), if the capture's document is one of the reports. */
  photoNumber: number | null
  hasStored: boolean
  /** Further suggestions waiting after this one. */
  waiting: number
}

export function HearingSuggestion({ capture, procedure, photoNumber, hasStored, waiting }: HearingSuggestionProps) {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const toast = useToast()
  const payload = capture.payload as HearingPayload
  // The parent keys this component by capture id: the cells are read once per suggestion. Values the person
  // already confirmed in the review queue are not violet any more.
  const [initial] = useState(() => cellsFromPayload(payload))
  const [aiKeys] = useState(() => {
    const confirmed = new Set(capture.confirmed.map((pointer) => keyForPointer(payload, pointer)))
    return Object.keys(initial.values).filter((key) => !confirmed.has(key))
  })
  const [chartKeys] = useState(() => chartKeysOf(payload))
  const empty = Object.keys(initial.values).length === 0

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: procedureKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['capture'] }),
      queryClient.invalidateQueries({ queryKey: ['thea'] }),
      queryClient.invalidateQueries({ queryKey: ['timeline'] }),
      queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
    ])

  const apply = useMutation({
    mutationFn: async ({ measurements, fromChart }: { measurements: Parameters<typeof payloadFromMeasurements>[0]; fromChart: ReadonlySet<string> }) => {
      const base = { performed_on: payload.performed_on ?? null, provider_name: payload.provider_name ?? null }
      await savePayload(capture.id, payloadFromMeasurements(measurements, base, fromChart) as Record<string, unknown>)
      return applyCapture(capture.id)
    },
    onSuccess: async () => {
      await refresh()
      toast(t('hearing.suggestion.applied'))
    },
  })
  const discard = useMutation({
    mutationFn: () => discardCapture(capture.id),
    onSuccess: async () => {
      await refresh()
      toast(t('hearing.suggestion.discarded'))
    },
  })
  const photoDate = payload.performed_on && payload.performed_on !== procedure.performedOn ? payload.performed_on : null
  const takeDate = useMutation({
    mutationFn: (performedOn: string) => updateProcedure(procedure.id, { performedOn }),
    onSuccess: async (updated) => {
      queryClient.setQueryData(procedureKeys.detail(procedure.id), updated)
      await refresh()
    },
  })

  const failure = apply.error ?? discard.error ?? takeDate.error
  const intro = (
    <div className="stack proc-hearing-suggestion-head">
      <p className="note-strip ki">
        <Icon name="sparkle" />
        <span className="stack proc-hearing-suggestion-text">
          <strong>{photoNumber ? t('hearing.suggestion.note', { n: photoNumber }) : t('hearing.suggestion.noteNoPhoto')}</strong>
          <span className="tiny muted">{empty ? t('hearing.suggestion.nothingFound') : t('hearing.suggestion.hint')}</span>
          {hasStored && !empty && <span className="tiny muted">{t('hearing.suggestion.merge')}</span>}
        </span>
      </p>
      {photoDate && (
        <p className="tiny proc-hearing-photo-date">
          {t('hearing.suggestion.photoDate', { date: formatDate(photoDate), current: formatDate(procedure.performedOn) })}{' '}
          <TextButton className="tiny" disabled={takeDate.isPending} onClick={() => takeDate.mutate(photoDate)}>
            {t('hearing.suggestion.takeDate')}
          </TextButton>
        </p>
      )}
    </div>
  )

  return (
    <div className="stack">
      <HearingEditor
        label={t('hearing.suggestion.title')}
        initial={initial}
        aiKeys={aiKeys}
        chartKeys={chartKeys}
        validateInitially
        intro={intro}
        busy={apply.isPending || discard.isPending}
        error={failure ? errorMessage(failure, t, 'procedures') : undefined}
        submitLabel={t('hearing.suggestion.apply')}
        submitIcon="check"
        onSubmit={(measurements, fromChart) => apply.mutate({ measurements, fromChart })}
        secondary={
          <Button variant="ghost" icon="x" busy={discard.isPending} disabled={apply.isPending} onClick={() => discard.mutate()}>
            {t('hearing.suggestion.discard')}
          </Button>
        }
      />
      {waiting > 0 && <p className="tiny muted">{t('hearing.suggestion.more', { count: waiting })}</p>}
    </div>
  )
}
