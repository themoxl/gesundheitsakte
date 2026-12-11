/**
 * A proposal card (thea.md §3 "Karte"): nothing is written until the human clicks "Übernehmen".
 * States: offen · übernommen · verworfen · veraltet (person switched).
 * "erfassen" (asked to enter or read values): if the page in view can read in place (`useTheaReader`, e.g. the
 * hearing test with its photos), a card that just arrived starts it right away and otherwise offers one button.
 * Without such a page the card holds "Werte auslesen" for the open document (opens the review). Every value is
 * checked by the person before anything is stored; Thea herself writes nothing.
 * "arztfrage": names the record the note will be attached to.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useInRouterContext } from 'react-router-dom'
import { DocumentExtract } from '@/core/capture/ExtractPanel'
import { formatDate } from '@/core/format'
import { useTheaOptional } from './TheaRoot'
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
  // Reading opens the review page; outside the app's router (isolated tests) the card offers nothing to start.
  const inRouter = useInRouterContext()
  const root = useTheaOptional()
  const reader = status === 'offen' && card.kind === 'erfassen' ? root?.readerFor(card.targetType, card.targetId) ?? null : null
  const readerRef = useRef(reader)
  readerRef.current = reader
  const [started, setStarted] = useState<string | null>(null)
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
  /** Start the page's reading; the card counts as taken once it really started (not when the preview was cancelled). */
  const startReading = async () => {
    const current = readerRef.current
    if (!current) return
    setBusy(true)
    setError(null)
    let ok = false
    try {
      ok = await current.start()
    } catch {
      ok = false
    } finally {
      setBusy(false)
    }
    if (!ok) return
    setStarted(current.label ?? '')
    await decide('apply')
  }
  // Asked to read ("mach doch"), Thea does it: a card that just arrived starts the reading of the page in view.
  useEffect(() => {
    if (root?.takeAutoStart(card.id) && readerRef.current) void startReading()
  }, []) // once, when the card appears
  const readingNote = card.kind === 'erfassen' && status === 'uebernommen'
  return (
    <div className="thea-card" data-status={status} data-kind={card.kind} role="group" aria-label={t(`card.kinds.${card.kind}`, { defaultValue: card.kind })}>
      <div className="thea-card-head">
        <span className="thea-kind">{t(`card.kinds.${card.kind}`, { defaultValue: card.kind })}</span>
        <span className="thea-card-state">{t(`card.states.${status}`)}</span>
      </div>
      <p className="thea-card-title">{card.title}</p>
      {card.details && <p className="thea-card-details">{card.details}</p>}
      {card.kind === 'arztfrage' && card.targetLabel && status === 'offen' && <p className="thea-card-note">{t('card.attachTo', { label: card.targetLabel })}</p>}
      {card.dueAt && <p className="thea-card-details">{t('card.due', { date: formatDate(card.dueAt) })}</p>}
      {status === 'veraltet' && <p className="thea-card-note">{t('card.staleText')}</p>}
      {readingNote && <p className="thea-card-note">{started ? t('card.readingStartedWhat', { what: started }) : t('card.readingStarted')}</p>}
      {reader ? (
        <div className="thea-card-actions">
          <button type="button" className="thea-btn primary" disabled={busy} onClick={() => void startReading()}>
            {reader.label ? t('card.startReadingWhat', { what: reader.label }) : t('card.startReading')}
          </button>
          <button type="button" className="thea-btn" disabled={busy} onClick={() => void decide('discard')}>
            {t('card.discard')}
          </button>
        </div>
      ) : status === 'offen' && card.kind === 'erfassen' && card.targetType !== 'document' ? (
        // Nothing on this page can read it: lead to the record, or say where reading happens.
        <div className="thea-card-actions">
          {card.targetUrl && inRouter && card.targetUrl !== window.location.pathname
            ? <Link className="thea-btn primary" to={card.targetUrl}>{t('card.open')}</Link>
            : <p className="thea-card-note">{t('card.readWhere')}</p>}
          <button type="button" className="thea-btn" disabled={busy} onClick={() => void decide('discard')}>
            {t('card.discard')}
          </button>
        </div>
      ) : status === 'offen' && card.kind === 'erfassen' && card.targetType === 'document' && card.targetId && inRouter ? (
        <div className="thea-card-extract">
          <DocumentExtract personId={card.personId} documentId={card.targetId} compact onStarted={() => void decide('apply')} />
          <button type="button" className="thea-btn" disabled={busy} onClick={() => void decide('discard')}>
            {t('card.discard')}
          </button>
        </div>
      ) : status === 'offen' && (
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
