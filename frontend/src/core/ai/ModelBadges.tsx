/**
 * Model capabilities as badges (Einstellungen › KI): geladen / nicht geladen, Bild, Werkzeuge, Denken, Kontext 32k.
 * Only what the server reports - unknown capabilities show no badge (never guessed from the model name).
 */
import { useTranslation } from 'react-i18next'
import { Badge } from '@/core/ui'
import type { AiModelInfo } from './api'

/** 32768 -> "32k", 131072 -> "128k", 200000 -> "200k", 1048576 -> "1M". */
export function formatContext(tokens: number): string {
  if (tokens >= 1_000_000) {
    const value = tokens % 1_048_576 === 0 ? tokens / 1_048_576 : tokens / 1_000_000
    return `${Number.isInteger(value) ? value : value.toFixed(1)}M`
  }
  if (tokens >= 1000) {
    const value = tokens % 1024 === 0 ? tokens / 1024 : Math.round(tokens / 1000)
    return `${value}k`
  }
  return String(tokens)
}

/** Allowed reasoning modes for a model: the reported options, or every level when the server reports none. */
export function reasoningChoices(model: AiModelInfo | null | undefined): Array<'off' | 'low' | 'medium' | 'high' | 'on'> {
  const options = model?.reasoning
  if (options && options.length > 0) {
    const allowed = new Set(options.map((o) => (o === 'none' ? 'off' : o)))
    if ([...allowed].every((o) => o === 'off' || o === 'on')) return ['off', 'on'].filter((o) => allowed.has(o)) as Array<'off' | 'on'>
    return (['off', 'low', 'medium', 'high'] as const).filter((o) => allowed.has(o))
  }
  return ['off', 'low', 'medium', 'high']
}

export function ModelBadges({ model, compact = false }: { model: AiModelInfo; compact?: boolean }) {
  const { t } = useTranslation('ai')
  const context = model.contextLength ?? null
  const max = model.maxContextLength ?? null
  return (
    <span className="ai-badges" data-testid={`model-badges-${model.id}`}>
      {model.loaded === true && <Badge tone="ok">{t('models.loaded')}</Badge>}
      {model.loaded === false && <Badge tone="neutral">{t('models.notLoaded')}</Badge>}
      {model.vision === true && <Badge tone="info">{t('models.vision')}</Badge>}
      {model.tools === true && !compact && <Badge tone="neutral">{t('models.tools')}</Badge>}
      {model.thinking === true && <Badge tone="neutral">{t('models.thinking')}</Badge>}
      {context !== null && (
        <Badge tone="neutral" title={max !== null && max !== context ? t('models.contextMaxTitle', { max: formatContext(max) }) : undefined}>
          {t('models.context', { value: formatContext(context) })}
        </Badge>
      )}
      {context === null && max !== null && <Badge tone="neutral">{t('models.contextMax', { value: formatContext(max) })}</Badge>}
      {model.outputLimit != null && !compact && <Badge tone="neutral">{t('models.output', { value: formatContext(model.outputLimit) })}</Badge>}
    </span>
  )
}
