import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { DESIGN_EVENT, DESIGN_STORAGE_KEY, getDesign, setDesign, storedDesign } from '@/core/design'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'

describe('design switch', () => {
  it('sets the attribute, persists, updates theme-color and fires design-gewechselt', () => {
    const meta = document.createElement('meta')
    meta.name = 'theme-color'
    document.head.appendChild(meta)
    const listener = vi.fn()
    window.addEventListener(DESIGN_EVENT, listener)
    setDesign('polarlicht')
    expect(document.documentElement.getAttribute('data-design')).toBe('polarlicht')
    expect(localStorage.getItem(DESIGN_STORAGE_KEY)).toBe('polarlicht')
    expect(meta.content).toBe('#13252a')
    expect((listener.mock.calls[0][0] as CustomEvent).detail).toEqual({ id: 'polarlicht' })
    window.removeEventListener(DESIGN_EVENT, listener)
    meta.remove()
  })

  it('falls back to Dämmerung for unknown values', () => {
    localStorage.setItem(DESIGN_STORAGE_KEY, 'pink')
    expect(storedDesign()).toBe('daemmerung')
    expect(setDesign('pink')).toBe('daemmerung')
  })

  it('theme menu persists locally and as server setting', async () => {
    const api = installFakeApi()
    renderApp('/')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Design' }, { timeout: 10000 }))
    await user.click(screen.getByRole('menuitemradio', { name: /Sternenlicht/ }))
    expect(getDesign()).toBe('sternenlicht')
    expect(localStorage.getItem(DESIGN_STORAGE_KEY)).toBe('sternenlicht')
    await waitFor(() => {
      const call = api.calls.find((c) => c.method === 'PUT' && c.path === '/api/v1/settings/user')
      expect(call?.body).toEqual({ values: { theme: 'sternenlicht' } })
    })
  })
})
