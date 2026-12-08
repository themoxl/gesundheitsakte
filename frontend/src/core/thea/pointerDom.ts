/**
 * Small DOM helpers for the pointer (replacing Provider-Oberflaeche `theaOutline.visible`/`isModal`).
 */

/** Is the element rendered and not hidden from users? */
export function visible(element: Element): boolean {
  if (element.closest('[hidden], [aria-hidden="true"], [inert]')) return false
  const check = (element as Element & { checkVisibility?: () => boolean }).checkVisibility
  return typeof check === 'function' ? check.call(element) : true
}

/** Is the dialog modal (blocks the page below)? */
export function isModal(dialog: Element): boolean {
  if (dialog.getAttribute('aria-modal') === 'true') return true
  if (dialog.tagName !== 'DIALOG') return false
  try {
    return dialog.matches(':modal')
  } catch {
    // Without `:modal` (older engines, jsdom) an open <dialog> counts as modal.
    return (dialog as HTMLDialogElement).open
  }
}

/** CSS attribute selector for `[data-thea-ref="<ref>"]` with proper escaping. */
export function refSelector(ref: string): string {
  const escaped =
    typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(ref) : ref.replace(/["\\]/g, '\\$&')
  return `[data-thea-ref="${escaped}"]`
}
