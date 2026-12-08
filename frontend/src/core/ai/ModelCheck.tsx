/**
 * „Modell prüfen" (Provider-Oberflaeche): reachable · model answers · JSON output · reads an image - measured step by step
 * with synthetic probes only. Cloud providers first show the egress preview of every probe; nothing leaves before
 * "Senden". The result list shows status, duration and tokens per step.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDateTime, formatNumber } from '@/core/format'
import { Badge, Button, Dialog, type Tone } from '@/core/ui'
import { aiKeys, checkPreview, CHECK_STEPS, runCheck, type AiCheck, type AiCheckPreview, type AiCheckStep, type AiCheckStepId, type AiProvider } from './api'
import { EgressPreviewContent } from './EgressPreviewDialog'
import { aiErrorMessage } from './errors'

const STATUS_TONE: Record<AiCheckStep['status'], Tone> = { ok: 'ok', warn: 'neutral', failed: 'info', skipped: 'neutral' }

function StepDetail({ step }: { step: AiCheckStep }) {
  const { t } = useTranslation('ai')
  const parts: string[] = []
  if (step.code) {
    const known = t(`check.codes.${step.code}`, { defaultValue: '', answer: step.answer ?? '' })
    parts.push(known || step.message || step.code)
  } else if (step.step === 'reachable' && step.detail) {
    parts.push(t('check.modelsListed', { count: Number(step.detail) }))
  } else if (step.step === 'json' && step.detail) {
    parts.push(t(`check.structured.${step.detail}`))
  }
  if (step.answer && step.status === 'ok' && step.step !== 'json') parts.push(t('check.answer', { answer: step.answer }))
  return <span>{parts.join(' · ') || '–'}</span>
}

function tokens(step: AiCheckStep, reasoningLabel: (count: number) => string): string {
  if (step.inputTokens == null && step.outputTokens == null) return '–'
  const base = `${formatNumber(step.inputTokens)} → ${formatNumber(step.outputTokens)}`
  return step.reasoningTokens ? `${base} ${reasoningLabel(step.reasoningTokens)}` : base
}

export function CheckResult({ check, running }: { check: AiCheck | null | undefined; running?: AiCheckStepId | null }) {
  const { t } = useTranslation('ai')
  if (!check && !running) return null
  const steps = check?.steps ?? {}
  const done = CHECK_STEPS.filter((s) => steps[s])
  const passed = done.filter((s) => steps[s]?.status === 'ok').length
  return (
    <div className="ai-check" data-testid="ai-check">
      {check && (
        <p className="tiny muted">
          {t('check.summary', { date: formatDateTime(check.checkedAt), model: check.model, passed, total: done.length })}
        </p>
      )}
      <div className="table-wrap">
        <table className="table dense">
          <thead>
            <tr>
              <th>{t('check.step')}</th>
              <th>{t('check.result')}</th>
              <th className="num">{t('settings.duration')}</th>
              <th className="num">{t('settings.tokens')}</th>
              <th>{t('check.detail')}</th>
            </tr>
          </thead>
          <tbody>
            {CHECK_STEPS.map((id) => {
              const step = steps[id]
              const isRunning = running === id
              if (!step && !isRunning) return null
              return (
                <tr key={id} data-testid={`check-step-${id}`}>
                  <td>{t(`check.steps.${id}`)}</td>
                  <td>
                    {isRunning ? (
                      <Badge tone="neutral">{t('check.running')}</Badge>
                    ) : step ? (
                      <Badge tone={STATUS_TONE[step.status]}>{t(`check.status.${step.status}`)}</Badge>
                    ) : null}
                  </td>
                  <td className="num">{step && !isRunning ? `${formatNumber(step.durationMs / 1000, 1)} s` : ''}</td>
                  <td className="num">{step && !isRunning ? tokens(step, (count) => t('check.reasoningTokens', { count })) : ''}</td>
                  <td className="small">{step && !isRunning ? <StepDetail step={step} /> : ''}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function CheckPreviewDialog({ preview, onConfirm, onCancel }: { preview: AiCheckPreview; onConfirm: () => void; onCancel: () => void }) {
  const { t } = useTranslation('ai')
  return (
    <Dialog
      open
      width={780}
      title={t('check.previewTitle')}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" icon="upload" onClick={onConfirm}>
            {t('preview.send')}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p className="small muted">{t('check.previewIntro', { count: preview.steps.length })}</p>
        {preview.steps.map((item) => (
          <details key={item.step} className="ai-preview-block" open={preview.steps.length === 1}>
            <summary>{t(`check.steps.${item.step}`)}</summary>
            <EgressPreviewContent preview={item.preview} />
          </details>
        ))}
      </div>
    </Dialog>
  )
}

/** "Modell prüfen" button + live result list for one provider. */
export function ModelCheck({ provider, model }: { provider: AiProvider; model?: string }) {
  const { t } = useTranslation('ai')
  const queryClient = useQueryClient()
  const [check, setCheck] = useState<AiCheck | null>(provider.check ?? null)
  const [running, setRunning] = useState<AiCheckStepId | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<AiCheckPreview | null>(null)
  const target = model ?? provider.model

  const execute = async (confirmed: AiCheckPreview | null) => {
    setError(null)
    try {
      for (const step of CHECK_STEPS) {
        setRunning(step)
        const item = confirmed?.steps.find((s) => s.step === step)
        const confirmations = item ? [{ step, previewId: item.preview.id, sha256: item.preview.sha256 }] : []
        if (step !== 'reachable' && confirmed && !item) continue
        const result = await runCheck(provider.id, { model: target, steps: [step], confirmations })
        setCheck(result)
      }
    } catch (cause) {
      setError(aiErrorMessage(cause, t))
    } finally {
      setRunning(null)
      await queryClient.invalidateQueries({ queryKey: aiKeys.providers })
      await queryClient.invalidateQueries({ queryKey: aiKeys.settings })
    }
  }

  const start = async () => {
    setError(null)
    if (provider.isLocal) {
      await execute(null)
      return
    }
    try {
      setRunning('reachable')
      setPreview(await checkPreview(provider.id, { model: target }))
    } catch (cause) {
      setError(aiErrorMessage(cause, t))
    } finally {
      setRunning(null)
    }
  }

  return (
    <div className="ai-check-wrap">
      <div className="row wrap">
        <Button size="small" icon="activity" busy={running !== null} onClick={() => void start()} data-testid={`check-${provider.id}`}>
          {t('check.run')}
        </Button>
        <span className="tiny muted">{provider.isLocal ? t('check.hintLocal') : t('check.hintCloud')}</span>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <CheckResult check={check} running={running} />
      {preview && (
        <CheckPreviewDialog
          preview={preview}
          onCancel={() => setPreview(null)}
          onConfirm={() => {
            const confirmed = preview
            setPreview(null)
            void execute(confirmed)
          }}
        />
      )}
    </div>
  )
}
