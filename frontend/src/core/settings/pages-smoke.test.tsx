import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'

describe('core pages render inside the shell', () => {
  beforeEach(() => {
    installFakeApi()
  })

  it.each([
    ['/persons', 'Personen'],
    ['/providers', 'Ärzte und Einrichtungen'],
    ['/documents', 'Dokumente'],
    ['/timeline', 'Zeitleiste'],
    ['/settings', 'Einstellungen'],
    ['/search?q=test', 'Suche'],
  ])('%s', { timeout: 20000 }, async (path, heading) => {
    renderApp(path)
    expect(await screen.findByRole('heading', { level: 1, name: heading }, { timeout: 15000 })).toBeInTheDocument()
  })
})
