import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { cx } from './cx'

export interface ToastOptions {
  tone?: 'default' | 'error' | 'info'
  /** e.g. "Rückgängig" after deleting */
  action?: { label: string; onClick: () => void }
}

interface ToastItem extends ToastOptions {
  id: number
  message: string
}

type Notify = (message: string, options?: ToastOptions) => void
const ToastContext = createContext<Notify>(() => {})

/** Toasts: 5 s, aria-live polite; errors stay until clicked (docs/design.md §7). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const next = useRef(1)
  const { t } = useTranslation()
  const dismiss = useCallback((id: number) => setItems((list) => list.filter((i) => i.id !== id)), [])
  const notify = useCallback<Notify>(
    (message, options = {}) => {
      const id = next.current++
      setItems((list) => [...list, { id, message, ...options }])
      if (options.tone !== 'error') window.setTimeout(() => dismiss(id), 5000)
    },
    [dismiss],
  )
  const value = useMemo(() => notify, [notify])
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-root" aria-live="polite" role="status">
        {items.map((item) => (
          <div key={item.id} className={cx('toast', item.tone === 'error' && 'error', item.tone === 'info' && 'info')}>
            <span>{item.message}</span>
            {item.action && (
              <button
                type="button"
                className="text-btn toast-action"
                onClick={() => {
                  item.action?.onClick()
                  dismiss(item.id)
                }}
              >
                {item.action.label}
              </button>
            )}
            {item.tone === 'error' && (
              <button
                type="button"
                className="text-btn toast-action"
                onClick={() => dismiss(item.id)}
              >
                {t('common:actions.close')}
              </button>
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): Notify {
  return useContext(ToastContext)
}
