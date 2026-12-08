/**
 * "Hier" (thea.md §8 TheaAussagen): statements of the current view - rule statements first, AI statements marked
 * "KI". Click on a statement with a target points at the element (`[data-thea-ref]`) or opens it; × hides it until
 * its fingerprint changes. "Thea genauer fragen" starts AI statements (cloud: egress preview first).
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { aiErrorMessage } from '@/core/ai'
import { aiStatementsPreview, startAiStatements } from './api'
import { entityUrl } from './links'
import { TheaQuellen } from './TheaQuelle'
import { useThea } from './TheaRoot'
import type { TheaAction, TheaStatement, TheaStatementsResponse } from './types'
import { toContextBody } from './useTheaContext'

function StatementCard({
  statement,
  onDismiss,
  onOpen,
}: {
  statement: TheaStatement
  onDismiss: () => void
  onOpen: (url: string) => void
}) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const target = statement.target
  const pointLabel = statement.actions?.find((a) => a.kind === 'zeigen')?.label || t('pointer.here')
  const show = () => {
    if (!target) return
    const found = thea.pointAtRef(`${target.type}:${target.id}`, pointLabel)
    if (!found) {
      const url = entityUrl(target)
      if (url) onOpen(url)
    }
  }
  const runAction = (action: TheaAction) => {
    if (action.kind === 'erinnerung_vorschlagen' || action.kind === 'arztfrage_vorschlagen') {
      void thea.proposeCard(statement, action).catch(() => undefined)
      return
    }
    const ref = action.target ?? target
    if (!ref) return
    if (action.kind === 'zeigen' && thea.pointAtRef(`${ref.type}:${ref.id}`, action.label || pointLabel)) return
    const url = entityUrl(ref)
    if (url) onOpen(url)
  }
  const actions = (statement.actions ?? []).filter((a) => a.kind !== 'zeigen' || !target)
  return (
    <li className="thea-statement" data-kind={statement.kind} data-tone={statement.tone} data-origin={statement.origin}>
      <div className="thea-statement-head">
        <span className="thea-kind">
          {t(`kinds.${statement.kind}`)}
          {statement.origin === 'ki' && <span className="thea-ki-badge">{t('kiBadge')}</span>}
        </span>
        <button type="button" className="thea-x" aria-label={t('dismiss')} title={t('dismiss')} onClick={onDismiss}>
          ×
        </button>
      </div>
      {target ? (
        <button type="button" className="thea-statement-text" onClick={show} title={t('showTarget')}>
          {statement.text}
        </button>
      ) : (
        <p>{statement.text}</p>
      )}
      <TheaQuellen sources={statement.sources} onOpen={onOpen} />
      {actions.length > 0 && (
        <div className="thea-statement-actions">
          {actions.map((action, index) => (
            <button key={index} type="button" className="thea-link" onClick={() => runAction(action)}>
              {action.label || t(`actions.${action.kind}`)}
            </button>
          ))}
        </div>
      )}
    </li>
  )
}

export function TheaAussagen({
  data,
  isError,
  isFetching,
  onOpen,
}: {
  data: TheaStatementsResponse | undefined
  isError: boolean
  isFetching: boolean
  onOpen: (url: string) => void
}) {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const queryClient = useQueryClient()
  const statements = (Array.isArray(data?.statements) ? data.statements : []).filter((s) => !thea.dismissed.has(s.id))
  const options = data?.aiOptions
  const aiState = data?.ai?.state ?? 'off'
  const running = aiState === 'queued' || aiState === 'running'
  const ask = useMutation({
    mutationFn: async () => {
      const ctx = thea.context
      if (!ctx) return
      const body = toContextBody(ctx)
      if (options?.requiresPreview) {
        const preview = await thea.confirmEgress(async () => (await aiStatementsPreview(body)).preview, { always: true })
        if (!preview) return
        await startAiStatements(body, preview)
      } else {
        await startAiStatements(body)
      }
      await queryClient.invalidateQueries({ queryKey: ['thea', 'statements'] })
    },
  })
  return (
    <section className="thea-section-block" aria-label={t('here')}>
      <h4 className="thea-section">{t('here')}</h4>
      {isError && <p className="thea-muted">{t('error')}</p>}
      {!isError && statements.length === 0 && <p className="thea-muted">{isFetching ? t('loading') : t('nothing')}</p>}
      <ul className="thea-statements">
        {statements.map((statement) => (
          <StatementCard key={statement.id} statement={statement} onDismiss={() => thea.dismiss(statement.id)} onOpen={onOpen} />
        ))}
      </ul>
      {options?.available && (
        <div className="thea-ask-more">
          <button type="button" className="thea-btn" disabled={running || ask.isPending} onClick={() => ask.mutate()}>
            {running ? t('askMore.running') : t('askMore.button')}
          </button>
          {options.requiresPreview && !running && <span className="thea-muted tiny">{t('askMore.cloudHint')}</span>}
          {aiState === 'error' && <p className="thea-note">{t('askMore.failed', { code: options.error ?? '' })}</p>}
          {ask.error && <p className="thea-note">{aiErrorMessage(ask.error, t)}</p>}
        </div>
      )}
    </section>
  )
}
