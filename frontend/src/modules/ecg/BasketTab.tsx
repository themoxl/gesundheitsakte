/**
 * "KI-Auswahl" (like the imaging source basket): up to six regions of original pages and time windows of curves,
 * a question, the shared egress preview (`@/core/ai`, always shown), then exactly the confirmed package is sent
 * (`/ecg/ai/ask`). The answer is AI output (dashed violet, "keine Diagnose"); the server-side guard replaces any
 * judgement with a fixed hint. An answer can be saved as a comment of kind "KI".
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/core/api'
import { aiErrorMessage, useEgressPreview } from '@/core/ai'
import { Badge, Button, Checkbox, EmptyState, Field, IconButton, Textarea, useToast } from '@/core/ui'
import { formatSeconds } from './paper'
import { aiAsk, aiPreview, createComment, cropUrl, MAX_BASKET, tracePlotUrl, type AiAnswer, type AiItem, type Rect } from './studio'

export type BasketItem =
  | { key: string; kind: 'page'; documentId: string; pageNo: number; crop: Rect; label: string }
  | { key: string; kind: 'trace'; traceId: string; lead: string | null; fromMs: number; toMs: number; label: string; reconstructed: boolean }

export interface BasketDraft {
  question: string
  includeMeasurements: boolean
  includeAnalysis: boolean
  includeComments: boolean
  answer: AiAnswer | null
  savedAnswer: boolean
}

export const EMPTY_DRAFT: BasketDraft = { question: '', includeMeasurements: true, includeAnalysis: true, includeComments: true, answer: null, savedAnswer: false }

export function basketKey(item: AiItem): string {
  if (item.kind === 'page') return `page:${item.documentId}:${item.pageNo}:${[item.crop?.x, item.crop?.y, item.crop?.w, item.crop?.h].map((v) => (v ?? 0).toFixed(3)).join(',')}`
  return `trace:${item.traceId}:${item.lead ?? '*'}:${Math.round(item.fromMs ?? 0)}:${Math.round(item.toMs ?? 0)}`
}

function basketError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const own = t(`ecg:errors.${error.code}`, { defaultValue: '' })
    if (own) return own
  }
  return aiErrorMessage(error, t)
}

export function BasketTab({
  examId,
  personId,
  items,
  canWrite,
  onRemove,
  onClear,
  draft,
  onDraft,
}: {
  examId: string
  personId: string
  items: BasketItem[]
  canWrite: boolean
  onRemove: (key: string) => void
  onClear: () => void
  draft: BasketDraft
  onDraft: (patch: Partial<BasketDraft>) => void
}) {
  const { t, i18n } = useTranslation('ecg')
  const client = useQueryClient()
  const toast = useToast()
  const locale = i18n.language === 'en' ? 'en' : 'de-DE'
  const egress = useEgressPreview()
  const [sending, setSending] = useState(false)
  const { question, includeMeasurements, includeAnalysis, includeComments, answer } = draft
  const ask = useMutation({
    mutationFn: async () => {
      onDraft({ answer: null, savedAnswer: false })
      const preview = await egress.confirm(
        () =>
          aiPreview({
            personId,
            examId,
            question: question.trim(),
            includeMeasurements,
            includeAnalysis,
            includeComments,
            items: items.map((item) =>
              item.kind === 'page'
                ? { kind: 'page', documentId: item.documentId, pageNo: item.pageNo, crop: item.crop }
                : { kind: 'trace', traceId: item.traceId, lead: item.lead, fromMs: item.fromMs, toMs: item.toMs },
            ),
          }),
        { always: true },
      )
      if (!preview) return null
      setSending(true)
      try {
        return await aiAsk(preview)
      } finally {
        setSending(false)
      }
    },
    onSuccess: (data) => {
      if (data) onDraft({ answer: data })
    },
  })
  const save = useMutation({
    mutationFn: (value: AiAnswer) => createComment(examId, { kind: 'ai', text: value.text, aiSignature: value.signature, level: 'info', tags: ['KI'] }),
    onSuccess: async () => {
      onDraft({ savedAnswer: true })
      await Promise.all([['ecg'], ['thea']].map((queryKey) => client.invalidateQueries({ queryKey })))
      toast(t('basket.saved'))
    },
  })
  const canPreview = items.length > 0 && question.trim().length > 0
  return (
    <div className="stack ecg-basket-tab">
      <p className="muted small">{t('basket.hint', { max: MAX_BASKET })}</p>
      {items.length === 0 ? (
        <EmptyState compact icon="sparkle" title={t('basket.empty')} text={t('basket.emptyHint')} />
      ) : (
        <ul className="ecg-basket" aria-label={t('basket.title')}>
          {items.map((item) => (
            <li key={item.key} className="ecg-basket-item">
              <img
                className="ecg-basket-thumb"
                src={item.kind === 'page' ? cropUrl(examId, item.documentId, item.pageNo, item.crop, 240) : tracePlotUrl(item.traceId, item.lead, item.fromMs, item.toMs, 240)}
                alt=""
                loading="lazy"
              />
              <span className="ecg-basket-info">
                <strong>{item.label}</strong>
                <span className="muted tiny">
                  {item.kind === 'page'
                    ? t('basket.pageItem', { page: item.pageNo })
                    : `${item.lead ? `${t('trace.lead')} ${item.lead}` : t('traces.allLeads')} · ${formatSeconds(item.fromMs, locale)} – ${formatSeconds(item.toMs, locale)}`}
                </span>
                {item.kind === 'trace' && item.reconstructed ? <span className="muted tiny">{t('source.digitized')}</span> : null}
              </span>
              <IconButton icon="x" label={t('basket.remove')} title={t('basket.remove')} onClick={() => onRemove(item.key)} />
            </li>
          ))}
        </ul>
      )}
      {items.length > 0 ? (
        <div className="row">
          <span className="muted tiny">{t('basket.count', { count: items.length, max: MAX_BASKET })}</span>
          <span className="spacer" />
          <Button size="small" variant="ghost" onClick={onClear}>
            {t('basket.clear')}
          </Button>
        </div>
      ) : null}
      <Field label={t('basket.question')}>
        <Textarea rows={3} value={question} maxLength={4000} onChange={(e) => onDraft({ question: e.target.value })} placeholder={t('basket.questionPlaceholder')} />
      </Field>
      <div className="stack ecg-basket-options">
        <Checkbox label={t('basket.includeMeasurements')} checked={includeMeasurements} onChange={(e) => onDraft({ includeMeasurements: e.target.checked })} />
        <Checkbox label={t('basket.includeAnalysis')} checked={includeAnalysis} onChange={(e) => onDraft({ includeAnalysis: e.target.checked })} />
        <Checkbox label={t('basket.includeComments')} checked={includeComments} onChange={(e) => onDraft({ includeComments: e.target.checked })} />
      </div>
      {ask.error ? (
        <p className="field-error" role="alert">
          {basketError(ask.error, t)}
        </p>
      ) : null}
      <Button variant="primary" icon="sparkle" onClick={() => ask.mutate()} disabled={!canPreview || ask.isPending} busy={egress.busy || sending}>
        {t('basket.preview')}
      </Button>
      <p className="muted tiny">{t('basket.boundary')}</p>
      {answer ? (
        <section className="ecg-ai-answer" aria-live="polite">
          <div className="row wrap">
            <Badge tone="ki">{t('basket.answerLabel')}</Badge>
            <span className="muted tiny">
              {answer.provider} · {answer.model}
            </span>
          </div>
          <p className="ecg-ai-text">{answer.text}</p>
          {answer.replaced ? <p className="muted tiny">{t('basket.replaced')}</p> : null}
          {answer.warning ? <p className="muted tiny">{answer.warning}</p> : null}
          {canWrite ? (
            <Button size="small" icon="note" disabled={draft.savedAnswer} busy={save.isPending} onClick={() => save.mutate(answer)}>
              {draft.savedAnswer ? t('basket.savedShort') : t('basket.saveComment')}
            </Button>
          ) : null}
          {save.error ? <p className="field-error">{basketError(save.error, t)}</p> : null}
        </section>
      ) : null}
      {egress.dialog}
    </div>
  )
}
