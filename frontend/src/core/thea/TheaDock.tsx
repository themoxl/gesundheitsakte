/**
 * Thea UI (docs/thea.md §8): docked side panel / floating window / bottom sheet (< 900 px), pill when collapsed,
 * off-pill when Thea is switched off. Rendered once by the app shell; pages only call useTheaContext().
 */
import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import { useInRouterContext, useNavigate } from 'react-router-dom'
import { TheaPanel } from './TheaPanel'
import { TheaPille } from './TheaPille'
import { useThea } from './TheaRoot'
import type { TheaUiState } from './types'
import { useTheaStatements } from './useTheaContext'
import './thea.css'

/** Router access only where a router exists (the dock is also rendered in tests without one). */
function NavBridge({ target }: { target: MutableRefObject<((to: string) => void) | null> }) {
  const navigate = useNavigate()
  useEffect(() => {
    target.current = (to: string) => navigate(to)
    return () => {
      target.current = null
    }
  }, [navigate, target])
  return null
}

export function TheaDock() {
  const thea = useThea()
  const inRouter = useInRouterContext()
  const navigate = useRef<((to: string) => void) | null>(null)
  const statements = useTheaStatements({ enabled: thea.settings.enabled })
  const visible = (Array.isArray(statements.data?.statements) ? statements.data.statements : []).filter((s) => !thea.dismissed.has(s.id))
  const conversation = thea.conversation
  const aiState = statements.data?.ai?.state
  const openCards = [...conversation.messages.map((m) => m.card), ...thea.cards].some((c) => c && thea.cardStatus(c) === 'offen')

  let state: TheaUiState = 'ready'
  if (conversation.streaming) state = conversation.hasDelta ? 'speaking' : 'thinking'
  else if (thea.waiting || openCards) state = 'waiting'
  else if (statements.isFetching || aiState === 'queued' || aiState === 'running') state = 'thinking'

  // focus the input only when the user opens Thea (not on page load with a remembered open dock)
  const [openedByUser, setOpenedByUser] = useState(false)
  const wasOpen = useRef(thea.open)
  useEffect(() => {
    if (thea.open && !wasOpen.current) setOpenedByUser(true)
    if (!thea.open) setOpenedByUser(false)
    wasOpen.current = thea.open
  }, [thea.open])

  const open = (url: string) => navigate.current?.(url)
  const bridge = inRouter ? <NavBridge target={navigate} /> : null

  if (!thea.settings.enabled) {
    return (
      <>
        {bridge}
        <TheaPille state="ready" count={0} off />
      </>
    )
  }
  if (!thea.open) {
    return (
      <>
        {bridge}
        <TheaPille state={state} count={visible.length} />
      </>
    )
  }
  return (
    <>
      {bridge}
      <TheaPanel
        state={state}
        statements={{ data: statements.data, isError: statements.isError, isFetching: statements.isFetching }}
        focusOnMount={openedByUser}
        onOpen={open}
      />
    </>
  )
}
