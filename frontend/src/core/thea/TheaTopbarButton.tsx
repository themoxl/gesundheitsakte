/**
 * Thea in the top bar (thea.md §8): shows and hides Thea. Hidden, neither pill nor window float over the page; shown
 * again, Thea comes back as she was (pill or open window). While hidden, the counter of new statements moves here.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from '@/core/ui'
import { visibleStatements } from './TheaDock'
import { useThea } from './TheaRoot'
import { useTheaStatements } from './useTheaContext'
import './thea.css'

export function TheaTopbarButton() {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const statements = useTheaStatements({ enabled: thea.settings.enabled })
  const count = thea.hidden && thea.settings.enabled ? visibleStatements(statements.data, thea.dismissed).length : 0
  const label = thea.hidden ? t('topbar.show') : t('topbar.hide')
  return (
    <button
      type="button"
      className="topbar-tool thea-topbar-toggle"
      aria-pressed={!thea.hidden}
      aria-label={count > 0 ? `${label} – ${t('topbar.news', { count })}` : label}
      title={label}
      onClick={thea.toggleHidden}
    >
      <Icon name="sparkle" />
      <span className="topbar-label">Thea</span>
      {count > 0 && (
        <span className="thea-topbar-count" aria-hidden="true">
          {count}
        </span>
      )}
    </button>
  )
}
