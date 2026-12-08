import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { InlineMarkdown, Markdown, settle } from './Markdown'

describe('Markdown (safe renderer)', () => {
  it('keeps HTML and scripts as text', () => {
    const { container } = render(<Markdown text={'<script>alert(1)</script> <img src=x onerror=alert(1)> **fett**'} />)
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toContain('<script>alert(1)</script>')
    expect(container.querySelector('strong')?.textContent).toBe('fett')
  })

  it('renders only http/https links (no javascript:, no mailto:)', () => {
    const { container } = render(
      <Markdown text={'[a](javascript:alert(1)) [b](mailto:x@example.org) <mailto:y@example.org> [c](https://example.org/info) http://example.org/x.'} />,
    )
    const links = Array.from(container.querySelectorAll('a'))
    expect(links.map((a) => a.getAttribute('href'))).toEqual(['https://example.org/info', 'http://example.org/x'])
    for (const link of links) {
      expect(link.getAttribute('rel')).toBe('noreferrer')
      expect(link.getAttribute('target')).toBe('_blank')
    }
    expect(container.textContent).toContain('a')
    expect(container.textContent).toContain('b')
  })

  it('renders lists, headings and code', () => {
    const { container } = render(<Markdown text={'## Titel\n\n- eins\n- zwei\n\n1. erst\n2. dann\n\n`code`'} />)
    expect(container.querySelector('h4')?.textContent).toBe('Titel')
    expect(container.querySelectorAll('ul > li')).toHaveLength(2)
    expect(container.querySelectorAll('ol > li')).toHaveLength(2)
    expect(container.querySelector('code')?.textContent).toBe('code')
    expect(container.firstElementChild).toHaveClass('markdown', 'thea-md')
  })

  it('aligns table cells via data attributes, not inline styles', () => {
    const { container } = render(<Markdown text={'| a | b |\n|:-:|--:|\n| 1 | 2 |'} />)
    const cells = container.querySelectorAll('td')
    expect(cells[0].getAttribute('data-align')).toBe('center')
    expect(cells[1].getAttribute('data-align')).toBe('right')
    expect(container.querySelector('[style]')).toBeNull()
  })

  it('settles a streamed half-finished answer', () => {
    expect(settle('Das ist **fe')).toBe('Das ist **fe**')
    expect(settle('Liste:\n-')).toBe('Liste:')
  })

  it('renders inline markdown', () => {
    const { container } = render(
      <p>
        <InlineMarkdown text={'*kursiv* und `x`'} />
      </p>,
    )
    expect(container.querySelector('em')?.textContent).toBe('kursiv')
  })
})
