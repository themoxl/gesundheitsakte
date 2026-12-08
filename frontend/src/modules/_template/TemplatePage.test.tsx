/**
 * Module test pattern: register the module's i18n namespace (only needed for the ignored template - real
 * modules are loaded automatically), fake the backend with installFakeApi, render the route in the app.
 */
import { screen, waitFor } from '@testing-library/react'
import { beforeAll, describe, expect, it } from 'vitest'
import i18n from '@/core/i18n'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import de from './i18n/de.json'
import templateModule from './index'

beforeAll(() => {
  i18n.addResourceBundle('de', 'template', de)
})

describe('template module', () => {
  it('declares every contract', () => {
    expect(templateModule.id).toBe('template')
    expect(templateModule.routes?.map((r) => r.path)).toEqual(['template', 'template/:entryId'])
    expect(templateModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
    expect(templateModule.captureReviewers?.[0].kind).toBe('template.entries')
  })

  it('renders the list page with the active person and publishes the Thea context', async () => {
    const api = installFakeApi({
      'GET /api/v1/template/entries': () => ({
        items: [
          {
            id: 'e1', personId: 'p1', title: 'Synthetischer Eintrag', entryDate: '2026-03-12', value: 1.5, note: null,
            dueDate: null, createdAt: '2026-03-12T10:00:00Z', updatedAt: '2026-03-12T10:00:00Z',
          },
        ],
        total: 1,
      }),
    })
    // the template is not in the registry, so its routes are mounted explicitly (real modules: renderApp('/labs'))
    renderApp('/template', templateModule.routes)
    expect(await screen.findByText('Synthetischer Eintrag', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('12.03.2026')).toBeInTheDocument()
    await waitFor(
      () => expect(api.calls.find((c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string }).module === 'template')).toBeTruthy(),
      { timeout: 10000 },
    )
  })
})
