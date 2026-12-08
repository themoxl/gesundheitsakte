import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { createGhost, TheaGhost, uniqueIds } from './TheaGhost'

describe('TheaGhost', () => {
  it('renders the SVG figure with state, motion and detail attributes', () => {
    const { container } = render(<TheaGhost size={30} state="thinking" motion={false} />)
    const host = container.querySelector('.thea-ghost-host')
    const svg = host?.querySelector('svg')
    expect(svg).not.toBeNull()
    expect(svg).toHaveClass('thea-ghost')
    expect(svg?.getAttribute('data-state')).toBe('thinking')
    expect(svg?.getAttribute('data-motion')).toBe('off')
    expect(svg?.getAttribute('data-detail')).toBe('full')
    expect(svg?.getAttribute('aria-hidden')).toBe('true')
    expect(host?.getAttribute('data-concept')).toBe('prisma')
  })

  it('switches the concept, keeps compact detail for small sizes and applies the palette', () => {
    const { container, rerender } = render(<TheaGhost concept="prisma" size={22} />)
    expect(container.querySelector('svg')).toHaveClass('ghost-prisma')
    expect(container.querySelector('svg')?.getAttribute('data-detail')).toBe('compact')
    rerender(<TheaGhost concept="pulsar" size={22} palette="sternenlicht" state="speaking" />)
    const svg = container.querySelector('svg')
    expect(svg).toHaveClass('ghost-pulsar')
    expect(svg?.getAttribute('data-state')).toBe('speaking')
    const host = container.querySelector<HTMLElement>('.thea-ghost-host')
    expect(host?.style.getPropertyValue('--ghost-core')).toBe('#91edff')
  })

  it('falls back to "ready" for unknown states', () => {
    const { container } = render(<TheaGhost state="dancing" />)
    expect(container.querySelector('svg')?.getAttribute('data-state')).toBe('ready')
  })

  it('makes ids unique per instance and rewrites url(#…) references', () => {
    const first = createGhost('orbit')!
    const second = createGhost('orbit')!
    const ids = (svg: SVGSVGElement) => Array.from(svg.querySelectorAll('[id]')).map((n) => n.id)
    expect(ids(first).length).toBeGreaterThan(0)
    expect(ids(first).some((id) => ids(second).includes(id))).toBe(false)
    const known = new Set(ids(first))
    const refs = Array.from(first.querySelectorAll('*'))
      .flatMap((n) => Array.from(n.attributes).map((a) => a.value))
      .flatMap((value) => Array.from(value.matchAll(/url\(\s*['"]?#([^)'"\s]+)/g)).map((m) => m[1]))
    for (const ref of refs) expect(known.has(ref)).toBe(true)
  })

  it('uniqueIds handles ids that are prefixes of other ids', () => {
    const svg = new DOMParser().parseFromString(
      '<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="a"/><linearGradient id="ab"/></defs><rect fill="url(#ab)"/><rect fill="url(#a)"/></svg>',
      'image/svg+xml',
    ).documentElement as unknown as SVGSVGElement
    uniqueIds(svg, 'p-')
    const fills = Array.from(svg.querySelectorAll('rect')).map((r) => r.getAttribute('fill'))
    expect(fills).toEqual(['url(#p-ab)', 'url(#p-a)'])
  })
})
