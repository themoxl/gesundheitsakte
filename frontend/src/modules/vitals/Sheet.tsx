/**
 * Bottom sheet for quick capture (docs/design.md §3 "Schnellerfassung"): native modal `<dialog>` (focus trap,
 * Escape closes), docked to the bottom on phones, a centred card on wider screens. Module-local (`vit-`).
 */
import { useEffect, useRef, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { IconButton } from '@/core/ui'

export interface SheetProps {
  title: string
  onClose: () => void
  onSubmit: () => void
  children: ReactNode
  footer: ReactNode
}

export function Sheet({ title, onClose, onSubmit, children, footer }: SheetProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const { t } = useTranslation()
  useEffect(() => {
    const dialog = ref.current
    if (!dialog || dialog.open) return
    if (typeof dialog.showModal === 'function') dialog.showModal()
    else dialog.setAttribute('open', '')
    return () => {
      if (typeof dialog.close === 'function' && dialog.open) dialog.close()
    }
  }, [])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onSubmit()
  }
  return (
    <dialog
      ref={ref}
      className="vit-sheet"
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <form onSubmit={submit} className="vit-sheet-form" noValidate>
        <div className="dialog-header">
          <h2>{title}</h2>
          <IconButton icon="x" label={t('common:actions.close')} onClick={onClose} />
        </div>
        <div className="dialog-body stack">{children}</div>
        <div className="dialog-footer">{footer}</div>
      </form>
    </dialog>
  )
}
