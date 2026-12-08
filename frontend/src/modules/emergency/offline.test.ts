/** Offline storage + logout watch (memory fallback: jsdom has no IndexedDB). Synthetic data only. */
import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Summary } from './api'
import { clearAll, disable, enable, ENABLED_KEY, enabledPersonIds, installOfflineLogoutWatch, isEnabled, loadSnapshot } from './offline'
import { i18nKey } from './SummarySections'

const summary = {
  person: { id: 'p1', displayName: 'Demo', birthDate: null, bloodGroup: null, color: 'person-1', emergencyContacts: [] },
  purpose: 'emergency',
  generatedAt: '2026-01-01T00:00:00Z',
  sections: [],
} as Summary

afterEach(async () => {
  await clearAll()
})

describe('offline store', () => {
  it('enables, stores and disables per person', async () => {
    await enable('p1', summary)
    await enable('p2', null)
    expect(isEnabled('p1') && isEnabled('p2')).toBe(true)
    expect(enabledPersonIds()).toEqual(['p1', 'p2'])
    expect((await loadSnapshot('p1'))?.summary.generatedAt).toBe('2026-01-01T00:00:00Z')
    expect(await loadSnapshot('p2')).toBeNull()
    await disable('p1')
    expect(isEnabled('p1')).toBe(false)
    expect(await loadSnapshot('p1')).toBeNull()
    expect(isEnabled('p2')).toBe(true)
  })

  it('tolerates broken stored flags', () => {
    localStorage.setItem(ENABLED_KEY, '{kaputt')
    expect(isEnabled('p1')).toBe(false)
  })
})

describe('logout watch', () => {
  it('clears only on an explicit authenticated:false answer', async () => {
    const client = new QueryClient()
    const onClear = vi.fn(async () => undefined)
    const stop = installOfflineLogoutWatch(client, onClear)
    client.setQueryData(['auth', 'status'], { needsSetup: false, authenticated: true })
    client.setQueryData(['other'], { authenticated: false })
    expect(onClear).not.toHaveBeenCalled()
    client.setQueryData(['auth', 'status'], { needsSetup: false, authenticated: false })
    expect(onClear).toHaveBeenCalledTimes(1)
    stop()
    client.setQueryData(['auth', 'status'], { needsSetup: false, authenticated: false })
    expect(onClear).toHaveBeenCalledTimes(1)
  })

  it('deletes stored copies with the default clearAll', async () => {
    await enable('p1', summary)
    const client = new QueryClient()
    const stop = installOfflineLogoutWatch(client)
    client.setQueryData(['auth', 'status'], { needsSetup: false, authenticated: false })
    await vi.waitFor(async () => expect(await loadSnapshot('p1')).toBeNull())
    expect(localStorage.getItem(ENABLED_KEY)).toBeNull()
    stop()
  })

  it('does not clear when the status request fails (offline)', async () => {
    await enable('p1', summary)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const stop = installOfflineLogoutWatch(client)
    await client
      .fetchQuery({ queryKey: ['auth', 'status'], queryFn: () => Promise.reject(new Error('offline')) })
      .catch(() => undefined)
    expect(await loadSnapshot('p1')).not.toBeNull()
    stop()
  })
})

describe('i18n keys', () => {
  it('accepts namespaced and dotted keys', () => {
    expect(i18nKey('allergies:summary.title')).toBe('allergies:summary.title')
    expect(i18nKey('persons.summary.person')).toBe('persons:summary.person')
    expect(i18nKey(null)).toBeNull()
  })
})
