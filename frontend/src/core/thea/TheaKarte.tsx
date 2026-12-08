/**
 * A proposal card (thea.md §3 "Karte"): nothing is written until the human clicks "Übernehmen".
 * States: offen · übernommen · verworfen · veraltet (person switched).
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '@/core/format'
import type { CardStatus, TheaCard } from './types'

export interface TheaKarteProps {
  card: TheaCard
  status: CardStatus
  onDecide: (decision: 'apply' | 'discard') => Promise<void>
  onRemove?: () => void
}

export function TheaKarte({ card, status, onDecide, onRemove }: TheaKarteProps) {
  const { t } = useTranslation('thea')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const decide = async (decision: 'apply' | 'discard') => {
    setBusy(true)
    setError(null)
    try {
      await onDecide(decision)
    } catch {
      setError(t('card.failed'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="thea-card" data-status={status} data-kind={card.kind} role="group" aria-label={t(`card.kinds.${card.kind}`, { defaultValue: card.kind })}>
      <div className="thea-card-head">
        <span className="thea-kind">{t(`card.kinds.${card.kind}`, { defaultValue: card.kind })}</span>
        <span className="thea-card-state">{t(`card.states.${status}`)}</span>
      </div>
      <p className="thea-card-title">{card.title}</p>
      {card.details && <p className="thea-card-details">{card.details}</p>}
      {card.dueAt && <p className="thea-card-details">{t('card.due', { date: formatDate(card.dueAt) })}</p>}
      {status === 'veraltet' && <p className="thea-card-note">{t('card.staleText')}</p>}
      {status === 'offen' && (
        <div className="thea-card-actions">
          <button type="button" className="thea-btn primary" disabled={busy} onClick={() => void decide('apply')}>
            {t('card.apply')}
          </button>
          <button type="button" className="thea-btn" disabled={busy} onClick={() => void decide('discard')}>
            {t('card.discard')}
          </button>
        </div>
      )}
      {status === 'veraltet' && onRemove && (
        <div className="thea-card-actions">
          <button type="button" className="thea-btn" onClick={onRemove}>
            {t('card.hide')}
          </button>
        </div>
      )}
      {error && <p className="thea-card-note">{error}</p>}
    </div>
  )
}
