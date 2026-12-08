/**
 * "Übersetzen": reconstruct a curve from the selected region of an original page (scan/photo/PDF page) or read the
 * vector curves of a device PDF. Settings (paper speed, gain or calibration pulse, lead bands, lead names), a
 * preview that stores nothing (quality, warnings, original crop next to the reconstruction), then "Speichern".
 * A reconstruction is always labelled "rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch".
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { formatNumber } from '@/core/format'
import { Badge, Button, Checkbox, Dialog, Field, Input, Select, useToast } from '@/core/ui'
import { msToMm } from './paper'
import { cropUrl, digitize, readVector, type Rect, type Reconstruction, type Trace } from './studio'
import { traceDuration, TraceView } from './TraceView'

export type ReconstructMode = 'scan' | 'vector'

export function ReconstructDialog({
  mode,
  examId,
  documentId,
  pageNo,
  crop,
  onClose,
  onSaved,
}: {
  mode: ReconstructMode
  examId: string
  documentId: string
  pageNo: number
  crop: Rect | null
  onClose: () => void
  onSaved: (trace: Trace) => void
}) {
  const { t } = useTranslation('ecg')
  const client = useQueryClient()
  const toast = useToast()
  const [speed, setSpeed] = useState('25')
  const [gain, setGain] = useState('auto')
  const [bands, setBands] = useState('auto')
  const [layout, setLayout] = useState<'parallel' | 'sequential'>('parallel')
  const [leadText, setLeadText] = useState('')
  const [label, setLabel] = useState('')
  const [calibration, setCalibration] = useState(true)
  const [pxPerMm, setPxPerMm] = useState('')
  const [preview, setPreview] = useState<Reconstruction | null>(null)
  const leads = leadText.split(/[,;\s]+/).map((value) => value.trim()).filter(Boolean)
  const run = useMutation({
    mutationFn: (save: boolean) => {
      const common = {
        documentId,
        pageNo,
        paperSpeed: Number(speed),
        gain: gain === 'auto' ? null : Number(gain),
        leads,
        detectCalibration: calibration,
        label: label.trim(),
        save,
      }
      if (mode === 'vector') return readVector(examId, { ...common, crop, layout })
      const manual = Number(pxPerMm.replace(',', '.'))
      return digitize(examId, {
        ...common,
        crop: crop ?? { x: 0, y: 0, w: 1, h: 1 },
        bands: bands === 'auto' ? null : Number(bands),
        pxPerMm: pxPerMm.trim() && manual > 1 ? manual : null,
      })
    },
    onSuccess: async (result, save) => {
      if (!save || !result.trace) {
        setPreview(result)
        return
      }
      await Promise.all([['ecg'], ['thea'], ['timeline']].map((queryKey) => client.invalidateQueries({ queryKey })))
      toast(t('reconstruct.saved'))
      onSaved(result.trace)
    },
  })
  const warnings = preview?.warnings ?? []
  const zoom = 2
  return (
    <Dialog
      open
      title={t(mode === 'vector' ? 'reconstruct.vectorTitle' : 'reconstruct.title')}
      onClose={onClose}
      width={980}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('common:actions.cancel')}
          </Button>
          <Button busy={run.isPending && run.variables === false} onClick={() => run.mutate(false)}>
            {t('reconstruct.preview')}
          </Button>
          <Button variant="primary" busy={run.isPending && run.variables === true} disabled={!preview} onClick={() => run.mutate(true)}>
            {t('common:actions.save')}
          </Button>
        </>
      }
    >
      <div className="stack">
        {mode === 'scan' ? (
          <div className="note-strip info">
            <p>{t('reconstruct.label')}</p>
          </div>
        ) : (
          <p className="muted small">{t('reconstruct.vectorHint')}</p>
        )}
        <div className="ecg-form-grid ecg-reconstruct-grid">
          <Field label={t('reconstruct.speed')}>
            <Select value={speed} onChange={(e) => setSpeed(e.target.value)} options={['25', '50', '12.5'].map((value) => ({ value, label: `${formatNumber(Number(value))} mm/s` }))} />
          </Field>
          <Field label={t('reconstruct.gain')} hint={t('reconstruct.gainHint')}>
            <Select value={gain} onChange={(e) => setGain(e.target.value)} options={[{ value: 'auto', label: t('reconstruct.gainAuto') }, ...['5', '10', '20'].map((value) => ({ value, label: `${value} mm/mV` }))]} />
          </Field>
          {mode === 'scan' ? (
            <Field label={t('reconstruct.bands')}>
              <Select value={bands} onChange={(e) => setBands(e.target.value)} options={[{ value: 'auto', label: t('reconstruct.bandsAuto') }, ...['1', '2', '3', '4', '6', '12'].map((value) => ({ value, label: value }))]} />
            </Field>
          ) : (
            <Field label={t('reconstruct.layout')}>
              <Select value={layout} onChange={(e) => setLayout(e.target.value as 'parallel' | 'sequential')} options={[{ value: 'parallel', label: t('reconstruct.parallel') }, { value: 'sequential', label: t('reconstruct.sequential') }]} />
            </Field>
          )}
          <Field label={t('reconstruct.leads')} hint={t('reconstruct.leadsHint')}>
            <Input value={leadText} onChange={(e) => setLeadText(e.target.value)} placeholder="I, II, III" />
          </Field>
          <Field label={t('reconstruct.name')}>
            <Input value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} placeholder={t('reconstruct.namePlaceholder')} />
          </Field>
          {mode === 'scan' ? (
            <Field label={t('reconstruct.pxPerMm')} hint={t('reconstruct.pxPerMmHint')}>
              <Input value={pxPerMm} inputMode="decimal" onChange={(e) => setPxPerMm(e.target.value)} />
            </Field>
          ) : null}
        </div>
        <Checkbox label={t('reconstruct.calibration')} checked={calibration} onChange={(e) => setCalibration(e.target.checked)} />
        {run.error ? (
          <p className="field-error" role="alert">
            {errorMessage(run.error, t, 'ecg')}
          </p>
        ) : null}
        {preview ? (
          <section className="stack ecg-preview" aria-label={t('reconstruct.previewTitle')}>
            <div className="row wrap">
              <strong>{t('reconstruct.previewTitle')}</strong>
              {preview.quality !== null && preview.quality !== undefined ? (
                <Badge tone={preview.quality >= 0.7 ? 'neutral' : 'warn'}>{t('reconstruct.quality', { value: formatNumber(Math.round(preview.quality * 100)) })}</Badge>
              ) : null}
              {preview.source === 'digitized' ? <Badge tone="info">{t('source.digitized')}</Badge> : <Badge tone="neutral">{t('source.pdf_vector')}</Badge>}
              <span className="muted small">{preview.analysis.map((a) => `${a.lead}: ${t('reconstruct.beats', { count: a.beats })}`).join(' · ')}</span>
            </div>
            {warnings.length ? (
              <ul className="ecg-warnings small">
                {warnings.map((code) => (
                  <li key={code}>{t(`reconstruct.warnings.${code}`, { defaultValue: code })}</li>
                ))}
              </ul>
            ) : null}
            <div className="ecg-scroll">
              <div className="ecg-stack" style={{ width: Math.round(msToMm(traceDuration(preview.data)) * zoom) }}>
                <figure className="ecg-figure">
                  <figcaption className="eyebrow">{t('sideBySide.original')}</figcaption>
                  <img className="ecg-original" src={cropUrl(examId, documentId, pageNo, crop ?? { x: 0, y: 0, w: 1, h: 1 }, 2400)} alt={t('sideBySide.original')} />
                </figure>
                <figure className="ecg-figure">
                  <figcaption className="eyebrow">{t(preview.source === 'digitized' ? 'sideBySide.reconstructed' : 'sideBySide.vector')}</figcaption>
                  <TraceView data={preview.data} label={t('reconstruct.previewTitle')} zoom={zoom} />
                </figure>
              </div>
            </div>
          </section>
        ) : null}
      </div>
    </Dialog>
  )
}
