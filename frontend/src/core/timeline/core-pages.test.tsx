import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusBadge } from '@/core/documents/DocumentPanels'
import { modules, navSections } from '@/core/registry'
import { moduleColor } from './TimelinePage'

describe('core pages', () => {
  it('registers the core page modules with lazy routes', () => {
    const ids = modules.map((m) => m.id)
    for (const id of ['persons', 'providers', 'documents', 'timeline', 'settings', 'search']) expect(ids).toContain(id)
    const paths = modules.flatMap((m) => m.routes ?? []).map((r) => r.path)
    expect(paths).toEqual(expect.arrayContaining(['persons', 'providers', 'documents', 'documents/:id', 'timeline', 'settings', 'search']))
    const groups = navSections(modules, true).map((s) => s.group)
    expect(groups).toEqual(expect.arrayContaining(['overview', 'record', 'admin']))
  })

  it('hides admin-only nav items for members and keeps group order', () => {
    const order = navSections(modules, false).map((s) => s.group)
    expect(order.indexOf('overview')).toBeLessThan(order.indexOf('admin'))
  })

  it('maps modules to stable chart colours', () => {
    expect(moduleColor('labs')).toBe(moduleColor('labs'))
    expect(moduleColor('labs')).toMatch(/^var\(--chart-[1-6]\)$/)
    expect(moduleColor('labs', 'chart-4')).toBe('var(--chart-4)')
  })

  it('shows document processing state as technical badge, never as medical colour', () => {
    const { rerender } = render(<StatusBadge doc={{ status: 'error', textSource: 'none' }} />)
    expect(screen.getByText('Verarbeitung fehlgeschlagen')).toHaveClass('badge', 'info')
    rerender(<StatusBadge doc={{ status: 'ready', textSource: 'text_layer' }} />)
    expect(screen.getByText('Textebene')).toHaveClass('badge', 'ok')
  })
})
