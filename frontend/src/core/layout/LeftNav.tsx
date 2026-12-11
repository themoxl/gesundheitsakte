import { useTranslation } from 'react-i18next'
import { Link, matchPath, NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '@/core/auth/AuthProvider'
import { modules, navSections, type NavItem } from '@/core/registry'
import { cx, Icon } from '@/core/ui'

function NavCount({ item }: { item: NavItem & { useCount: NonNullable<NavItem['useCount']> } }) {
  const result = item.useCount()
  if (!result || !result.count) return null
  return <span className={cx('nav-count', result.alert && 'alert')}>{result.count}</span>
}

/** Left navigation built from the module registry (groups in NAV_GROUPS order). */
export function LeftNav({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useTranslation()
  const { isAdmin } = useAuth()
  const { pathname } = useLocation()
  const sections = navSections(modules, isAdmin)
  return (
    <nav className="nav" aria-label={t('common:shell.menu')}>
      {sections.map((section) => (
        <div key={section.group} className="nav">
          <div className="nav-section">{t(`common:nav.groups.${section.group}`)}</div>
          {section.items.map((item) => {
            const label = t(item.label)
            const content = <>
              <Icon name={item.icon} />
              <span className="nav-label">{label}</span>
              {item.useCount && <NavCount item={item as NavItem & { useCount: NonNullable<NavItem['useCount']> }} />}
            </>
            const aliasActive = item.matchPaths?.some((path) => matchPath({ path, end: false }, pathname))
            return aliasActive ? (
              <Link key={item.id} to={item.to} className="nav-item active" aria-current="page" title={label} aria-label={label} onClick={onNavigate}>
                {content}
              </Link>
            ) : (
              <NavLink key={item.id} to={item.to} end={item.end} className="nav-item" title={label} aria-label={label} onClick={onNavigate}>
                {content}
              </NavLink>
            )
          })}
        </div>
      ))}
    </nav>
  )
}
