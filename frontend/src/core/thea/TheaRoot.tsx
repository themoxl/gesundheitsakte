/**
 * TheaRoot (docs/thea.md §8): status, settings, preferences, current page context, conversation, cards,
 * Alt+T, `data-thea-docked` + `--thea-dock-breite` on <html>.
 * Named "Root", not "Provider", to avoid confusion with the backend TheaProvider (statement supplier).
 * The UI (dock panel / float / bottom sheet / pill) is <TheaDock/>; pages publish context with useTheaContext().
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'
import { aiErrorMessage, useEgressPreview, type AiPreview, type EgressPreviewController } from '@/core/ai'
import {
  applyCard,
  askPreview,
  cancelAsk,
  createCard,
  DEFAULT_SETTINGS,
  discardCard,
  dismissStatement,
  getSettings,
  getStatus,
  getThread,
  listThreads,
  newThread,
  putSettings,
  resetDismissed as resetDismissedApi,
  streamAsk,
  theaKeys,
  type AskEvent,
} from './api'
import { loadPrefs, savePrefs, type TheaPrefs } from './prefs'
import { pointAtRef } from './TheaPointer'
import type { CardStatus, ChatMessage, TheaAction, TheaCard, TheaContextInput, TheaMessage, TheaReader, TheaSettings, TheaStatement, TheaStatus } from './types'
import { toContextBody } from './useTheaContext'
import { dockWidth, viewSize, type ViewSize } from './windowGeometry'

interface Entry {
  id: string
  ctx: TheaContextInput
}

export interface ConversationState {
  /** Person the conversation belongs to (`null` = family) */
  personKey: string | null
  threadId: string | null
  messages: ChatMessage[]
  loading: boolean
  streaming: boolean
  /** First delta arrived (ghost "speaking") */
  hasDelta: boolean
  runId: string | null
  lastQuestion: string | null
}

export interface TheaRootState {
  prefs: TheaPrefs
  open: boolean
  /** Opening also shows a hidden Thea */
  setOpen: (open: boolean) => void
  /** Like Alt+T: a hidden Thea is shown and opened */
  toggle: () => void
  /** Hidden via the top bar: no pill, no window; showing again restores the pill or the open window */
  hidden: boolean
  toggleHidden: () => void
  /** Docked and open on a wide screen: the app frame makes room (`--thea-dock-breite`) */
  docked: boolean
  narrow: boolean
  context: TheaContextInput | null
  publish: (id: string, ctx: TheaContextInput) => void
  unpublish: (id: string) => void
  dismissed: ReadonlySet<string>
  dismiss: (statementId: string) => void
  // --- additive (agent B) ---
  updatePrefs: (patch: Partial<TheaPrefs>, options?: { persist?: boolean }) => void
  viewport: ViewSize
  /** Effective docked width (clamped to the window) */
  dockWidthPx: number
  settings: TheaSettings
  saveSettings: (patch: Partial<TheaSettings>) => Promise<void>
  status: TheaStatus | undefined
  /** Person of the current context (`null` = family screen) */
  personId: string | null
  conversation: ConversationState
  send: (text: string) => Promise<void>
  cancel: () => void
  retry: () => void
  startNewThread: () => Promise<void>
  /** Standalone proposals (from statement actions) of the current person */
  cards: TheaCard[]
  cardStatus: (card: TheaCard) => CardStatus
  proposeCard: (statement: TheaStatement, action: TheaAction) => Promise<void>
  decideCard: (card: TheaCard, decision: 'apply' | 'discard') => Promise<void>
  /** Hide a stale proposal locally */
  removeCard: (cardId: string) => void
  confirmEgress: EgressPreviewController['confirm']
  /** An egress preview is open (ghost "waiting") */
  waiting: boolean
  pointAtRef: typeof pointAtRef
  resetDismissed: () => Promise<void>
  /** Pages that can read values in place register here (`useTheaReader`); a reading card starts them. */
  registerReader: (key: string, reader: TheaReader) => () => void
  readerFor: (type: string | null | undefined, id: string | null | undefined) => TheaReader | null
  /** True once for a reading card that just arrived in the conversation: that card starts the reading itself. */
  takeAutoStart: (cardId: string) => boolean
}

const TheaRootContext = createContext<TheaRootState | null>(null)
const DISMISS_KEY = 'gesundheitsakte.thea.ausgeblendet.v1'
const NARROW_QUERY = '(max-width: 899px)'

function loadDismissed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(DISMISS_KEY) ?? '[]') as string[])
  } catch {
    return new Set()
  }
}

function storeDismissed(set: Set<string>): void {
  try {
    localStorage.setItem(DISMISS_KEY, JSON.stringify([...set].slice(-500)))
  } catch {
    /* storage blocked */
  }
}

let localIds = 0
const localId = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${++localIds}`

export function toChatMessage(message: TheaMessage): ChatMessage {
  const status = (['done', 'refused', 'cancelled', 'error'] as const).find((s) => s === message.status) ?? 'done'
  return {
    id: message.id,
    role: message.role === 'user' ? 'user' : 'assistant',
    text: message.text ?? '',
    status,
    sources: Array.isArray(message.sources) ? message.sources : [],
    warnings: Array.isArray(message.warnings) ? message.warnings : [],
    card: message.card ?? null,
    errorCode: message.errorCode ?? null,
  }
}

const EMPTY_CONVERSATION: ConversationState = {
  personKey: null,
  threadId: null,
  messages: [],
  loading: false,
  streaming: false,
  hasDelta: false,
  runId: null,
  lastQuestion: null,
}

export function TheaRoot({ children }: { children: ReactNode }) {
  const { t } = useTranslation('thea')
  const queryClient = useQueryClient()
  const { confirm: confirmEgress, dialog: egressDialog } = useEgressPreview()
  const [prefs, setPrefsState] = useState<TheaPrefs>(loadPrefs)
  const readers = useRef(new Map<string, TheaReader>())
  const [readerVersion, setReaderVersion] = useState(0)
  const freshCards = useRef(new Set<string>())
  const [stack, setStack] = useState<Entry[]>([])
  const [dismissed, setDismissed] = useState<Set<string>>(loadDismissed)
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW_QUERY).matches)
  const [viewport, setViewport] = useState<ViewSize>(viewSize)
  const [conversation, setConversation] = useState<ConversationState>(EMPTY_CONVERSATION)
  const [cards, setCards] = useState<TheaCard[]>([])
  const [stale, setStale] = useState<Set<string>>(() => new Set())
  const [waiting, setWaiting] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const conversationRef = useRef(conversation)
  conversationRef.current = conversation

  const context = stack.length ? stack[stack.length - 1].ctx : null
  const personId = context?.personId ?? null

  useEffect(() => {
    const media = window.matchMedia(NARROW_QUERY)
    const onChange = () => setNarrow(media.matches)
    media.addEventListener?.('change', onChange)
    const onResize = () => setViewport(viewSize())
    window.addEventListener('resize', onResize)
    return () => {
      media.removeEventListener?.('change', onChange)
      window.removeEventListener('resize', onResize)
    }
  }, [])

  const updatePrefs = useCallback((patch: Partial<TheaPrefs>, options?: { persist?: boolean }) => {
    setPrefsState((p) => {
      const next = { ...p, ...patch }
      if (options?.persist !== false) savePrefs(next)
      return next
    })
  }, [])
  const setOpen = useCallback((open: boolean) => updatePrefs(open ? { open, hidden: false } : { open }), [updatePrefs])
  const toggle = useCallback(() => setOpen(prefs.hidden || !prefs.open), [prefs.hidden, prefs.open, setOpen])
  const toggleHidden = useCallback(() => updatePrefs({ hidden: !prefs.hidden }), [prefs.hidden, updatePrefs])

  // --- server settings + status ------------------------------------------------------------------
  // TheaRoot also lives above the login page: only query once logged in (a 401 would otherwise stick)
  const { authenticated } = useAuth()
  const settingsQuery = useQuery({ queryKey: theaKeys.settings, queryFn: getSettings, staleTime: 300_000, enabled: authenticated })
  const settings = settingsQuery.data ?? DEFAULT_SETTINGS
  const statusQuery = useQuery({
    queryKey: theaKeys.status(personId),
    queryFn: () => getStatus(personId),
    staleTime: 60_000,
    enabled: authenticated,
  })
  const status = statusQuery.data && typeof statusQuery.data === 'object' && 'ai' in statusQuery.data ? statusQuery.data : undefined

  const saveSettings = useCallback(
    async (patch: Partial<TheaSettings>) => {
      const saved = await putSettings(patch)
      queryClient.setQueryData(theaKeys.settings, { ...DEFAULT_SETTINGS, ...saved })
      await queryClient.invalidateQueries({ queryKey: ['thea', 'statements'] })
    },
    [queryClient],
  )

  const docked = prefs.open && !prefs.hidden && prefs.layout === 'dock' && !narrow && settings.enabled
  const dockWidthPx = dockWidth(prefs.dockWidth, viewport)
  useEffect(() => {
    const root = document.documentElement
    if (docked) root.setAttribute('data-thea-docked', '')
    else root.removeAttribute('data-thea-docked')
    root.style.setProperty('--thea-dock-breite', `${dockWidthPx}px`)
  }, [docked, dockWidthPx])

  // Alt+T toggles (not with Ctrl/AltGr/Shift/Meta, no key repeat), a hidden Thea opens - thea.md §8 "Tastatur"
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.repeat || !event.altKey || event.ctrlKey || event.shiftKey || event.metaKey) return
      if (event.key.toLowerCase() !== 't' && event.code !== 'KeyT') return
      event.preventDefault()
      setPrefsState((p) => {
        const next = { ...p, open: p.hidden || !p.open, hidden: false }
        savePrefs(next)
        return next
      })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const publish = useCallback((id: string, ctx: TheaContextInput) => {
    setStack((list) => {
      const index = list.findIndex((e) => e.id === id)
      if (index === -1) return [...list, { id, ctx }]
      const copy = list.slice()
      copy[index] = { id, ctx }
      return copy
    })
  }, [])
  const unpublish = useCallback((id: string) => setStack((list) => list.filter((e) => e.id !== id)), [])
  const dismiss = useCallback((statementId: string) => {
    setDismissed((set) => {
      const next = new Set(set).add(statementId)
      storeDismissed(next)
      return next
    })
    dismissStatement(statementId).catch(() => undefined)
  }, [])
  const resetDismissed = useCallback(async () => {
    await resetDismissedApi()
    setDismissed(new Set())
    storeDismissed(new Set())
    await queryClient.invalidateQueries({ queryKey: ['thea', 'statements'] })
  }, [queryClient])

  // --- conversation --------------------------------------------------------------------------------
  const stopStream = useCallback(() => {
    const runId = conversationRef.current.runId
    if (runId) cancelAsk(runId).catch(() => undefined)
    abortRef.current?.abort()
    abortRef.current = null
  }, [])

  // Person switch: running stream ends, open cards become stale, the new person's conversation loads.
  const lastPerson = useRef<string | null | undefined>(undefined)
  useEffect(() => {
    if (!context) return
    if (lastPerson.current === undefined) {
      lastPerson.current = personId
      return
    }
    if (lastPerson.current === personId) return
    lastPerson.current = personId
    stopStream()
    const current = conversationRef.current
    // open proposals stay visible as "veraltet" (they cannot be applied any more)
    const carried = [
      ...current.messages.map((m) => m.card).filter((c): c is TheaCard => c !== null && c.status === 'offen'),
      ...cards.filter((c) => c.status === 'offen'),
    ]
    setStale((set) => new Set([...set, ...carried.map((c) => c.id)]))
    setCards(carried)
    setConversation((c) => ({
      ...c,
      streaming: false,
      hasDelta: false,
      runId: null,
      messages: c.messages.map((m) => (m.status === 'streaming' ? { ...m, status: 'cancelled' } : m)),
    }))
  }, [context, personId, stopStream, cards])

  // Load the latest thread of the person when the panel is open.
  const loadKey = `${personId ?? '-'}`
  const loadedKey = useRef<string | null>(null)
  useEffect(() => {
    if (!prefs.open || !settings.enabled || !context) return
    if (loadedKey.current === loadKey) return
    loadedKey.current = loadKey
    let active = true
    setConversation({ ...EMPTY_CONVERSATION, personKey: personId, loading: true })
    ;(async () => {
      try {
        const threads = await listThreads(personId)
        const thread = threads.find((th) => !th.archived) ?? null
        const messages = thread ? await getThread(thread.id) : []
        if (!active) return
        setConversation({ ...EMPTY_CONVERSATION, personKey: personId, threadId: thread?.id ?? null, messages: messages.map(toChatMessage) })
      } catch {
        if (active) setConversation({ ...EMPTY_CONVERSATION, personKey: personId })
      }
    })()
    return () => {
      active = false
    }
  }, [prefs.open, settings.enabled, context, loadKey, personId])

  const patchMessage = useCallback((id: string, patch: (m: ChatMessage) => ChatMessage) => {
    setConversation((c) => ({ ...c, messages: c.messages.map((m) => (m.id === id ? patch(m) : m)) }))
  }, [])

  const send = useCallback(
    async (text: string) => {
      const question = text.trim()
      if (!question || !context || conversationRef.current.streaming) return
      const body = toContextBody(context)
      const personKey = context.personId ?? null
      let threadId = conversationRef.current.threadId
      const userId = localId('u')
      const answerId = localId('a')
      const fail = (cause: unknown) => {
        const code = cause instanceof ApiError ? cause.code : 'unknown'
        patchMessage(answerId, (m) => ({ ...m, status: 'error', errorCode: code, errorText: aiErrorMessage(cause, t) }))
        setConversation((c) => ({ ...c, streaming: false, hasDelta: false, runId: null }))
      }
      let preview: AiPreview | null = null
      if (status?.ai === 'cloud') {
        setWaiting(true)
        try {
          preview = await confirmEgress(
            async () => {
              const result = await askPreview({ context: body, message: question, threadId })
              threadId = result.threadId
              return result.preview
            },
            { note: t('chat.followUpNote') },
          )
        } catch (cause) {
          setConversation((c) => ({
            ...c,
            lastQuestion: question,
            messages: [
              ...c.messages,
              { id: userId, role: 'user', text: question, status: 'done', sources: [], warnings: [], card: null },
              { id: answerId, role: 'assistant', text: '', status: 'error', sources: [], warnings: [], card: null, errorCode: cause instanceof ApiError ? cause.code : 'unknown', errorText: aiErrorMessage(cause, t) },
            ],
          }))
          return
        } finally {
          setWaiting(false)
        }
        if (!preview) return
      }
      const controller = new AbortController()
      abortRef.current = controller
      setConversation((c) => ({
        ...c,
        personKey,
        threadId,
        streaming: true,
        hasDelta: false,
        runId: null,
        lastQuestion: question,
        messages: [
          ...c.messages,
          { id: userId, role: 'user', text: question, status: 'done', sources: [], warnings: [], card: null },
          { id: answerId, role: 'assistant', text: '', status: 'streaming', sources: [], warnings: [], card: null },
        ],
      }))
      const onEvent = (event: AskEvent) => {
        if (controller.signal.aborted) return
        switch (event.event) {
          case 'status':
            setConversation((c) => ({
              ...c,
              runId: event.data.runId ?? c.runId,
              threadId: event.data.threadId ?? c.threadId,
              hasDelta: c.hasDelta || event.data.state === 'speaking',
            }))
            break
          case 'delta':
            setConversation((c) => ({ ...c, hasDelta: true }))
            patchMessage(answerId, (m) => ({ ...m, text: m.text + event.data.text }))
            break
          case 'sources':
            patchMessage(answerId, (m) => ({ ...m, sources: Array.isArray(event.data) ? event.data : [] }))
            break
          case 'warning':
            patchMessage(answerId, (m) => ({ ...m, warnings: [...m.warnings, event.data.text] }))
            break
          case 'card':
            if (event.data.kind === 'erfassen') freshCards.current.add(event.data.id)
            patchMessage(answerId, (m) => ({ ...m, card: event.data }))
            break
          case 'done':
            patchMessage(answerId, (m) => ({ ...m, status: event.data.status === 'refused' ? 'refused' : event.data.status === 'cancelled' ? 'cancelled' : 'done' }))
            setConversation((c) => ({ ...c, streaming: false, hasDelta: false, runId: null, threadId: event.data.threadId ?? c.threadId }))
            break
          case 'error':
            patchMessage(answerId, (m) => ({ ...m, status: 'error', errorCode: event.data.code, errorText: event.data.message }))
            setConversation((c) => ({ ...c, streaming: false, hasDelta: false, runId: null }))
            break
        }
      }
      try {
        await streamAsk(
          { context: body, message: question, threadId, previewId: preview?.id ?? null, previewSha256: preview?.sha256 ?? null },
          onEvent,
          controller.signal,
        )
        setConversation((c) => (c.streaming && abortRef.current === controller ? { ...c, streaming: false, hasDelta: false } : c))
        patchMessage(answerId, (m) => (m.status === 'streaming' ? { ...m, status: 'done' } : m))
        await queryClient.invalidateQueries({ queryKey: ['thea', 'threads'] })
      } catch (cause) {
        if (controller.signal.aborted) {
          patchMessage(answerId, (m) => (m.status === 'streaming' ? { ...m, status: 'cancelled' } : m))
          setConversation((c) => ({ ...c, streaming: false, hasDelta: false, runId: null }))
          return
        }
        fail(cause)
      } finally {
        if (abortRef.current === controller) abortRef.current = null
      }
    },
    [context, status?.ai, confirmEgress, patchMessage, queryClient, t],
  )

  const cancel = useCallback(() => {
    stopStream()
    setConversation((c) => ({
      ...c,
      streaming: false,
      hasDelta: false,
      runId: null,
      messages: c.messages.map((m) => (m.status === 'streaming' ? { ...m, status: 'cancelled' } : m)),
    }))
  }, [stopStream])

  const retry = useCallback(() => {
    const question = conversationRef.current.lastQuestion
    if (!question) return
    setConversation((c) => {
      const messages = c.messages.slice()
      if (messages.at(-1)?.status === 'error') messages.pop()
      if (messages.at(-1)?.role === 'user') messages.pop()
      return { ...c, messages }
    })
    void send(question)
  }, [send])

  const startNewThread = useCallback(async () => {
    stopStream()
    const thread = await newThread(personId)
    setConversation({ ...EMPTY_CONVERSATION, personKey: personId, threadId: (thread as { id?: string } | null)?.id ?? null })
    setCards([])
    await queryClient.invalidateQueries({ queryKey: ['thea', 'threads'] })
  }, [personId, queryClient, stopStream])

  // --- cards ---------------------------------------------------------------------------------------
  const replaceCard = useCallback((card: TheaCard) => {
    setCards((list) => list.map((c) => (c.id === card.id ? card : c)))
    setConversation((c) => ({ ...c, messages: c.messages.map((m) => (m.card?.id === card.id ? { ...m, card } : m)) }))
  }, [])

  const cardStatus = useCallback(
    (card: TheaCard): CardStatus => {
      if (stale.has(card.id) && card.status === 'offen') return 'veraltet'
      return (['offen', 'uebernommen', 'verworfen', 'veraltet'] as const).find((s) => s === card.status) ?? 'offen'
    },
    [stale],
  )

  const proposeCard = useCallback(
    async (statement: TheaStatement, action: TheaAction) => {
      if (!personId) return
      const payload = (action.payload ?? {}) as Record<string, unknown>
      const title = String(payload.title ?? action.label ?? statement.text).slice(0, 300)
      const dueRaw = payload.dueAt ?? payload.due_at
      const card = await createCard({
        kind: action.kind === 'erinnerung_vorschlagen' ? 'erinnerung' : 'arztfrage',
        personId,
        title,
        dueAt: typeof dueRaw === 'string' ? dueRaw : null,
        details: typeof payload.details === 'string' ? payload.details : null,
        statementId: statement.id,
        threadId: conversationRef.current.threadId,
      })
      setCards((list) => [...list, card])
    },
    [personId],
  )

  const decideCard = useCallback(
    async (card: TheaCard, decision: 'apply' | 'discard') => {
      try {
        const updated = decision === 'apply' ? await applyCard(card.id, personId) : await discardCard(card.id, personId)
        replaceCard(updated)
        if (decision === 'apply') {
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ['thea'] }),
            queryClient.invalidateQueries({ queryKey: ['reminders'] }),
            queryClient.invalidateQueries({ queryKey: ['notes'] }),
          ])
        }
      } catch (cause) {
        if (cause instanceof ApiError && cause.code === 'card_stale') {
          replaceCard({ ...card, status: 'veraltet' })
          return
        }
        throw cause
      }
    },
    [personId, queryClient, replaceCard],
  )

  const removeCard = useCallback((cardId: string) => setCards((list) => list.filter((c) => c.id !== cardId)), [])

  const registerReader = useCallback((key: string, reader: TheaReader) => {
    readers.current.set(key, reader)
    setReaderVersion((version) => version + 1)
    return () => {
      if (readers.current.get(key) !== reader) return
      readers.current.delete(key)
      setReaderVersion((version) => version + 1)
    }
  }, [])
  // readerVersion: a new function whenever a page registers or leaves, so open cards re-render
  const readerFor = useCallback(
    (type: string | null | undefined, id: string | null | undefined) => (type && id && readerVersion >= 0 ? readers.current.get(`${type}:${id}`) ?? null : null),
    [readerVersion],
  )
  const takeAutoStart = useCallback((cardId: string) => freshCards.current.delete(cardId), [])

  const value = useMemo<TheaRootState>(
    () => ({
      prefs,
      open: prefs.open,
      setOpen,
      toggle,
      hidden: prefs.hidden,
      toggleHidden,
      docked,
      narrow,
      context,
      publish,
      unpublish,
      dismissed,
      dismiss,
      updatePrefs,
      viewport,
      dockWidthPx,
      settings,
      saveSettings,
      status,
      personId,
      conversation,
      send,
      cancel,
      retry,
      startNewThread,
      cards,
      cardStatus,
      proposeCard,
      decideCard,
      removeCard,
      confirmEgress,
      waiting,
      pointAtRef,
      resetDismissed,
      registerReader,
      readerFor,
      takeAutoStart,
    }),
    [
      prefs,
      setOpen,
      toggle,
      toggleHidden,
      docked,
      narrow,
      context,
      publish,
      unpublish,
      dismissed,
      dismiss,
      updatePrefs,
      viewport,
      dockWidthPx,
      settings,
      saveSettings,
      status,
      personId,
      conversation,
      send,
      cancel,
      retry,
      startNewThread,
      cards,
      cardStatus,
      proposeCard,
      decideCard,
      removeCard,
      confirmEgress,
      waiting,
      resetDismissed,
      registerReader,
      readerFor,
      takeAutoStart,
    ],
  )
  return (
    <TheaRootContext.Provider value={value}>
      {children}
      {egressDialog}
    </TheaRootContext.Provider>
  )
}

export function useThea(): TheaRootState {
  const value = useContext(TheaRootContext)
  if (!value) throw new Error('useThea outside TheaRoot')
  return value
}

/** Optional access (components that may render outside TheaRoot, e.g. in tests). */
export function useTheaOptional(): TheaRootState | null {
  return useContext(TheaRootContext)
}
