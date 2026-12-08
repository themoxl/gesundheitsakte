import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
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
  const sections = navSections(modules, isAdmin)
  return (
    <nav className="nav" aria-label={t('common:shell.menu')}>
      {sections.map((section) => (
        <div key={section.group} className="nav">
          <div className="nav-section">{t(`common:nav.groups.${section.group}`)}</div>
          {section.items.map((item) => (
            <NavLink
              key={item.id}
              to={item.to}
              end={item.end}
              className="nav-item"
              title={t(item.label)}
              onClick={onNavigate}
            >
              <Icon name={item.icon} />
              <span className="nav-label">{t(item.label)}</span>
              {item.useCount && <NavCount item={item as NavItem & { useCount: NonNullable<NavItem['useCount']> }} />}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  )
}
