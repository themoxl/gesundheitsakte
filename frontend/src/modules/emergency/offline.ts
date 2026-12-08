/**
 * Opt-in offline copy of the emergency summary, per person and per device.
 *
 * - Which persons are enabled: localStorage `gesundheitsakte.emergency.offline.v1` (array of person ids).
 * - Snapshots: IndexedDB database `gesundheitsakte-emergency`, store `snapshots`, key = person id,
 *   value `{ summary, savedAt }`. Falls back to memory where IndexedDB is unavailable (tests, blocked storage).
 * - The copy is unencrypted browser storage on this device only. It is replaced on every online load,
 *   deleted when switched off, and all copies are deleted on logout (see `installOfflineLogoutWatch`).
 */
import type { QueryClient } from '@tanstack/react-query'
import type { Summary } from './api'

export const ENABLED_KEY = 'gesundheitsakte.emergency.offline.v1'
const DB_NAME = 'gesundheitsakte-emergency'
const STORE = 'snapshots'

export interface Snapshot {
  personId: string
  summary: Summary
  savedAt: string
}

const memory = new Map<string, Snapshot>()

function readEnabled(): string[] {
  try {
    const raw = localStorage.getItem(ENABLED_KEY)
    const parsed: unknown = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === 'string') : []
  } catch {
    return []
  }
}

function writeEnabled(ids: string[]): void {
  try {
    if (ids.length) localStorage.setItem(ENABLED_KEY, JSON.stringify(ids))
    else localStorage.removeItem(ENABLED_KEY)
  } catch {
    /* storage blocked: offline copy stays off */
  }
}

export function isEnabled(personId: string): boolean {
  return readEnabled().includes(personId)
}

export function enabledPersonIds(): string[] {
  return readEnabled()
}

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null)
  return new Promise((resolve) => {
    try {
      const request = indexedDB.open(DB_NAME, 1)
      request.onupgradeneeded = () => {
        if (!request.result.objectStoreNames.contains(STORE)) request.result.createObjectStore(STORE, { keyPath: 'personId' })
      }
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => resolve(null)
      request.onblocked = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
}

async function withStore<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T> | null): Promise<T | undefined> {
  const db = await openDb()
  if (!db) return undefined
  try {
    return await new Promise<T | undefined>((resolve, reject) => {
      const tx = db.transaction(STORE, mode)
      const request = run(tx.objectStore(STORE))
      let result: T | undefined
      if (request) request.onsuccess = () => (result = request.result)
      tx.oncomplete = () => resolve(result)
      tx.onerror = () => reject(tx.error)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}

const hasIndexedDb = () => typeof indexedDB !== 'undefined'

export async function saveSnapshot(personId: string, summary: Summary, savedAt = new Date().toISOString()): Promise<void> {
  const snapshot: Snapshot = { personId, summary, savedAt }
  if (!hasIndexedDb()) {
    memory.set(personId, snapshot)
    return
  }
  await withStore('readwrite', (store) => store.put(snapshot))
}

export async function loadSnapshot(personId: string): Promise<Snapshot | null> {
  if (!hasIndexedDb()) return memory.get(personId) ?? null
  const value = await withStore<Snapshot | undefined>('readonly', (store) => store.get(personId) as IDBRequest<Snapshot | undefined>)
  return value ?? null
}

async function deleteSnapshot(personId: string): Promise<void> {
  memory.delete(personId)
  if (hasIndexedDb()) await withStore('readwrite', (store) => store.delete(personId))
}

/** Switch offline storage on for one person and store the current summary right away. */
export async function enable(personId: string, summary: Summary | null): Promise<void> {
  const ids = readEnabled()
  if (!ids.includes(personId)) writeEnabled([...ids, personId])
  if (summary) await saveSnapshot(personId, summary)
}

/** Switch off for one person and delete its snapshot from this device. */
export async function disable(personId: string): Promise<void> {
  writeEnabled(readEnabled().filter((id) => id !== personId))
  await deleteSnapshot(personId)
}

/** Delete every snapshot and every opt-in on this device (logout). */
export async function clearAll(): Promise<void> {
  writeEnabled([])
  memory.clear()
  if (!hasIndexedDb()) return
  await withStore('readwrite', (store) => store.clear())
}

/**
 * Deletes all offline copies as soon as the server answers the auth status with `authenticated: false`
 * (explicit logout or expired session). Network errors (offline) never clear. Returns an unsubscribe function.
 */
export function installOfflineLogoutWatch(client: QueryClient, onClear: () => Promise<void> = clearAll): () => void {
  return client.getQueryCache().subscribe((event) => {
    if (event.type !== 'updated' || event.action.type !== 'success') return
    const key = event.query.queryKey
    if (key[0] !== 'auth' || key[1] !== 'status') return
    const data = event.query.state.data as { authenticated?: boolean } | undefined
    if (data?.authenticated === false) void onClear().catch(() => undefined)
  })
}
