/**
 * Area navigation of the viewer (`areaNav`, like Labor): inside `/imaging/studies/…` the left sidebar shows only
 * "‹ Alle Bereiche" (shell), "‹ Alle Untersuchungen" and the viewer's own series list - not the global menu with the
 * series list somewhere below it. The viewer renders its list into the slot published here (portal), so the shell's
 * "Alle Bereiche" toggle swaps the whole area for the global menu and back.
 */
import { useCallback, useRef, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Icon } from '@/core/ui'

export interface ImagingAreaSlot {
  element: HTMLElement
  /** closes the phone drawer (the shell's area `onNavigate`) */
  onNavigate: () => void
}

let current: ImagingAreaSlot | null = null
const listeners = new Set<() => void>()

function publish(slot: ImagingAreaSlot | null) {
  current = slot
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** The mounted area slot (or `null` while the global menu is shown instead). */
export function useImagingAreaSlot(): ImagingAreaSlot | null {
  return useSyncExternalStore(
    subscribe,
    () => current,
    () => null,
  )
}

export function ImagingAreaNav({ onNavigate }: { onNavigate: () => void }) {
  const { t } = useTranslation('imaging')
  const navigate = useRef(onNavigate)
  navigate.current = onNavigate
  const slotRef = useCallback((element: HTMLDivElement | null) => {
    publish(element ? { element, onNavigate: () => navigate.current() } : null)
  }, [])
  return (
    <>
      <nav className="nav img-area-nav" aria-label={t('nav.viewerArea')}>
        <Link to="/imaging" className="nav-item" title={t('viewer.backToLibrary')} aria-label={t('viewer.backToLibrary')} onClick={onNavigate}>
          <Icon name="chevron-left" />
          <span className="nav-label">{t('viewer.backToLibrary')}</span>
        </Link>
      </nav>
      <div className="img-area-slot" ref={slotRef} />
    </>
  )
}
