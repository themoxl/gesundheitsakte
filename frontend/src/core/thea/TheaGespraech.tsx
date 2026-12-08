/**
 * Conversation (thea.md §8 TheaGespraech): messages of the person's thread, answers streamed through the safe
 * Markdown renderer, source chips and cool warnings below, end states Fertig · Abgebrochen · Fehler.
 * Enter sends, Shift+Enter makes a new line. Cloud: every message goes through the egress preview first.
 */
import { forwardRef, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Markdown } from './Markdown'
import { TheaKarte } from './TheaKarte'
import { TheaQuellen } from './TheaQuelle'
import { useThea } from './TheaRoot'
import type { ChatMessage } from './types'

function errorText(message: ChatMessage, provider: string | null | undefined, t: TFunction): string {
  if (message.errorCode === 'unreachable' || message.errorCode === 'timeout') {
    return t('chat.unreachable', { provider: provider || t('chat.theModel') })
  }
  return message.errorText || t('chat.failed')
}

function Message({ message, onOpen }: { message: ChatMessage; onOpen: (url: string) => void }) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  if (message.role === 'user') {
    return (
      <li className="thea-msg" data-role="user">
        <p>{message.text}</p>
      </li>
    )
  }
  const streaming = message.status === 'streaming'
  return (
    <li className="thea-msg" data-role="assistant" data-status={message.status}>
      {message.text ? (
        <Markdown text={message.text} streaming={streaming} className="thea-md" />
      ) : streaming ? (
        <p className="thea-muted">{t('loading')}</p>
      ) : null}
      {message.status === 'error' && (
        <div className="thea-note" role="status">
          <span>{errorText(message, thea.status?.provider, t)}</span>
          <button type="button" className="thea-link" onClick={thea.retry}>
            {t('chat.retry')}
          </button>
        </div>
      )}
      <TheaQuellen sources={message.sources} onOpen={onOpen} />
      {message.warnings.map((warning, index) => (
        <p key={index} className="thea-warning">
          {warning}
        </p>
      ))}
      {message.card && (
        <TheaKarte
          card={message.card}
          status={thea.cardStatus(message.card)}
          onDecide={(decision) => thea.decideCard(message.card!, decision)}
        />
      )}
      {!streaming && message.status !== 'error' && <span className="thea-msg-state">{t(`chat.states.${message.status}`)}</span>}
    </li>
  )
}

export function TheaGespraech({ onOpen }: { onOpen: (url: string) => void }) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const { messages, loading } = thea.conversation
  const list = useRef<HTMLOListElement>(null)
  useEffect(() => {
    const element = list.current
    if (element && typeof element.scrollTo === 'function') element.scrollTo({ top: element.scrollHeight })
  }, [messages])
  return (
    <section className="thea-section-block thea-chat" aria-label={t('chat.title')}>
      <h4 className="thea-section">{t('chat.title')}</h4>
      {loading && <p className="thea-muted">{t('loading')}</p>}
      {!loading && messages.length === 0 && thea.cards.length === 0 && <p className="thea-greeting">{t('chat.greeting')}</p>}
      <ol className="thea-messages" ref={list}>
        {messages.map((message) => (
          <Message key={message.id} message={message} onOpen={onOpen} />
        ))}
      </ol>
      {thea.cards.map((card) => (
        <TheaKarte
          key={card.id}
          card={card}
          status={thea.cardStatus(card)}
          onDecide={(decision) => thea.decideCard(card, decision)}
          onRemove={() => thea.removeCard(card.id)}
        />
      ))}
    </section>
  )
}

/** Input at the bottom of the panel. Disabled with the thea.md §6 texts when AI is off or blocked. */
export const TheaComposer = forwardRef<HTMLTextAreaElement>(function TheaComposer(_props, ref) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const { persons } = useActivePerson()
  const [text, setText] = useState('')
  const ai = thea.status?.ai
  const available = (ai === 'lokal' || ai === 'cloud') && thea.context !== null
  const person = thea.personId ? persons.find((p) => p.id === thea.personId) : undefined
  let disabledText = t('aiOff')
  if (ai === 'gesperrt') {
    disabledText = thea.status?.localOnly.person && person ? t('localOnlyPerson', { name: person.displayName }) : t('localOnlyGlobal')
  }
  const streaming = thea.conversation.streaming
  const submit = () => {
    const value = text.trim()
    if (!value || streaming || !available) return
    setText('')
    void thea.send(value)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      submit()
    }
  }
  return (
    <footer className="thea-foot">
      <div className="thea-composer">
        <textarea
          ref={ref}
          className="thea-input"
          rows={2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={!available}
          placeholder={available ? t('askPlaceholder') : disabledText}
          aria-label={t('askPlaceholder')}
        />
        {streaming ? (
          <button type="button" className="thea-btn" onClick={thea.cancel}>
            {t('chat.stop')}
          </button>
        ) : (
          <button type="button" className="thea-btn primary" disabled={!available || !text.trim()} onClick={submit}>
            {t('chat.send')}
          </button>
        )}
      </div>
      {ai === 'cloud' && <p className="thea-disclaimer">{t('chat.cloudHint')}</p>}
      <p className="thea-disclaimer">{t('disclaimer')}</p>
    </footer>
  )
})
