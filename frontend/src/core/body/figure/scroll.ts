/**
 * Scrolls the page so that `element` starts at the top of what the person sees, below the sticky page head
 * (the element's `scroll-margin-top`). Only the nearest scrolling ancestor moves: `scrollIntoView` would also
 * shift every clipped container around it, the app frame included.
 */
export function bringToTop(element: HTMLElement | null): void {
  if (!element) return
  let scroller = element.parentElement
  while (scroller && !/auto|scroll/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement
  if (!scroller || typeof scroller.scrollTo !== 'function') return
  const reduced = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const margin = parseFloat(getComputedStyle(element).scrollMarginTop) || 0
  const top = scroller.scrollTop + element.getBoundingClientRect().top - scroller.getBoundingClientRect().top - margin
  scroller.scrollTo({ top: Math.max(0, top), behavior: reduced ? 'auto' : 'smooth' })
}
