import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, useLocation, useMatch, useNavigate, useSearchParams, type Location } from 'react-router-dom'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Icon } from '@/core/ui'

const matrixObservations = new WeakMap<Location, { personId: string; observationId: string }>()

/** Makes the selected value available to the sidebar for the lifetime of this matrix view. */
export function useLabMatrixObservation(personId: string, observationId?: string | null) {
  const location = useLocation()
  useEffect(() => {
    if (observationId) matrixObservations.set(location, { personId, observationId })
    return () => { matrixObservations.delete(location) }
  }, [location, personId, observationId])
}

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
  const location = useLocation()
  const navigate = useNavigate()
  const { personId } = useActivePerson()
  const [params] = useSearchParams()
  const recommendations = Boolean(index) && params.get('tab') === 'recommendations'
  const recommendationsPath = '/labs?tab=recommendations'
  return (
    <nav className="nav" aria-label={t('nav.title')}>
      <div className="nav-section">{t('nav.title')}</div>
      <LabOverviewLink className="nav-item" label={t('nav.overview')} active={Boolean(index) && !recommendations} onNavigate={onNavigate}>
        <Icon name="flask" />
        <span className="nav-label">{t('nav.overview')}</span>
      </LabOverviewLink>
      <Link to={recommendationsPath} className="nav-item" title={t('recommendations.tab')}
        aria-label={t('recommendations.tab')} aria-current={recommendations ? 'page' : undefined}
        onClick={(event) => {
          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
          onNavigate()
          const selection = matrixObservations.get(location)
          if (selection && selection.personId === personId) {
            event.preventDefault()
            void navigate(`${recommendationsPath}&observation=${encodeURIComponent(selection.observationId)}`)
          }
        }}>
        <Icon name="note" />
        <span className="nav-label">{t('recommendations.tab')}</span>
      </Link>
      <NavLink to="/labs/compare" end className="nav-item" title={t('compare.title')}
        aria-label={t('compare.title')} onClick={onNavigate}>
        <Icon name="calendar" />
        <span className="nav-label">{t('compare.title')}</span>
      </NavLink>
    </nav>
  )
}
