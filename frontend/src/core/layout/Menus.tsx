import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { api } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { DESIGNS, getDesign, setDesign, type DesignId } from '@/core/design'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Icon, personColorVar, Popover } from '@/core/ui'

/** Saves the design locally and (best effort) as server setting `theme`. */
export function useDesignSwitch(): [DesignId, (id: DesignId) => void] {
  const [design, setState] = useState<DesignId>(getDesign)
  const { authenticated } = useAuth()
  const queryClient = useQueryClient()
  const change = (id: DesignId) => {
    setState(setDesign(id))
    if (authenticated) {
      void api.PUT('/api/v1/settings/user', { body: { values: { theme: id } } }).then(() =>
        queryClient.invalidateQueries({ queryKey: ['settings'] }),
      )
    }
  }
  return [design, change]
}

export function ThemeMenu() {
  const { t } = useTranslation()
  const anchor = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [design, change] = useDesignSwitch()
  return (
    <>
      <button
        ref={anchor}
        type="button"
        className="topbar-tool"
        aria-haspopup="menu"
        aria-expanded={open}
        title={t('common:shell.theme')}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="theme" />
        <span className="topbar-label">{t('common:shell.theme')}</span>
      </button>
      <Popover anchor={anchor} open={open} onClose={() => setOpen(false)} align="end" label={t('common:shell.theme')}>
        <div className="pop-items">
          {DESIGNS.map((d) => (
            <button
              key={d.id}
              type="button"
              role="menuitemradio"
              aria-checked={design === d.id}
              onClick={() => {
                change(d.id)
                setOpen(false)
              }}
            >
              <span className="design-swatch" data-design-swatch={d.id} aria-hidden="true" />
              <span>
                {d.name}
                <br />
                <span className="tiny muted">{d.tones}</span>
              </span>
            </button>
          ))}
        </div>
      </Popover>
    </>
  )
}

export function PersonSwitcher() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const anchor = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const { persons, person, setPersonId } = useActivePerson()
  return (
    <>
      <button
        ref={anchor}
        type="button"
        className="person-switch"
        aria-haspopup="menu"
        aria-expanded={open}
        title={t('common:shell.choosePerson')}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="person-dot" aria-hidden="true" />
        <span>{person?.displayName ?? t('common:shell.noPerson')}</span>
        <Icon name="chevron-down" />
      </button>
      <Popover anchor={anchor} open={open} onClose={() => setOpen(false)} label={t('common:shell.choosePerson')}>
        <div className="pop-items">
          {persons.map((p) => (
            <button
              key={p.id}
              type="button"
              role="menuitemradio"
              aria-checked={p.id === person?.id}
              onClick={() => {
                setPersonId(p.id)
                setOpen(false)
              }}
            >
              <span className="person-dot" style={{ '--person': personColorVar(p.color) } as CSSProperties} aria-hidden="true" />
              {p.displayName}
            </button>
          ))}
          <div className="pop-sep" />
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false)
              navigate('/persons')
            }}
          >
            <Icon name="users" />
            {t('common:shell.managePersons')}
          </button>
        </div>
      </Popover>
    </>
  )
}

export function UserMenu() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const anchor = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const { me, logout } = useAuth()
  return (
    <>
      <button
        ref={anchor}
        type="button"
        className="topbar-tool"
        aria-haspopup="menu"
        aria-expanded={open}
        title={t('common:shell.user')}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="user" />
        <span className="topbar-label">{me?.displayName || me?.username}</span>
      </button>
      <Popover anchor={anchor} open={open} onClose={() => setOpen(false)} align="end" label={t('common:shell.user')}>
        <div className="pop-head tiny muted">{me?.username}</div>
        <div className="pop-items">
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false)
              navigate('/settings')
            }}
          >
            <Icon name="settings" />
            {t('common:shell.settings')}
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false)
              void logout().then(() => navigate('/login'))
            }}
          >
            <Icon name="logout" />
            {t('common:shell.logout')}
          </button>
        </div>
      </Popover>
    </>
  )
}
