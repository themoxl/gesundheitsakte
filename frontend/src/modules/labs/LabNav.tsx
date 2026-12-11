import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation, useMatch, useNavigate, useSearchParams } from 'react-router-dom'
import { Icon } from '@/core/ui'

/** Use the history entry containing the matrix view, with a fallback for direct links. */
export function LabOverviewLink({ children, className, label, active, onNavigate }: {
  children: ReactNode
  className?: string
  label?: string
  active?: boolean
  onNavigate?: () => void
}) {
  const { state } = useLocation()
  const navigate = useNavigate()
  return (
    <Link
      to="/labs"
      className={className}
      aria-label={label}
      title={label}
      aria-current={active ? 'page' : undefined}
      onClick={(event) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
        onNavigate?.()
        if (state?.fromLabMatrix === true) {
          event.preventDefault()
          void navigate(-1)
        }
      }}
    >
      {children}
    </Link>
  )
}

export function LabNav({ onNavigate }: { onNavigate: () => void }) {
  const { t } = useTranslation('labs')
  const index = useMatch('/labs')
  const [params] = useSearchParams()
  const report = Boolean(index) && ['report', 'recommendations'].includes(params.get('tab') ?? '')
  return (
    <nav className="nav" aria-label={t('nav.title')}>
      <div className="nav-section">{t('nav.title')}</div>
      <LabOverviewLink className="nav-item" label={t('nav.overview')} active={Boolean(index) && !report} onNavigate={onNavigate}>
        <Icon name="flask" />
        <span className="nav-label">{t('nav.overview')}</span>
      </LabOverviewLink>
      <NavLink to="/labs/compare" end className="nav-item" title={t('compare.title')}
        aria-label={t('compare.title')} onClick={onNavigate}>
        <Icon name="activity" />
        <span className="nav-label">{t('compare.title')}</span>
      </NavLink>
      <Link to="/labs?tab=report" className="nav-item" title={t('recommendations.tab')}
        aria-label={t('recommendations.tab')} aria-current={report ? 'page' : undefined} onClick={onNavigate}>
        <Icon name="document" />
        <span className="nav-label">{t('recommendations.tab')}</span>
      </Link>
    </nav>
  )
}
