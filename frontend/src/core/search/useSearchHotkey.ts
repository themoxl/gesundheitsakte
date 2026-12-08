import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

/** True for Ctrl+K / Cmd+K without Alt (AltGr) or Shift. */
export function isSearchHotkey(event: KeyboardEvent): boolean {
  return (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k'
}

/**
 * Global Ctrl/Cmd+K: focuses (and selects) the top bar search input `.topbar-search input` if present, otherwise
 * opens `/search`. Never fires inside Thea (`[data-thea]`). A handler that already took the key (e.g. an
 * embedded `TopbarSearch`) marks it with `preventDefault()` and is respected.
 */
export function useSearchHotkey(): void {
  const navigate = useNavigate()
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat || !isSearchHotkey(event)) return
      const target = event.target as HTMLElement | null
      if (target?.closest?.('[data-thea]')) return
      event.preventDefault()
      const input = document.querySelector<HTMLInputElement>('.topbar-search input')
      if (input) {
        input.focus()
        input.select()
      } else {
        navigate('/search')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navigate])
}
