import { createContext, useContext, useState, useCallback, useRef } from 'react'

const ToastContext = createContext(null)

export function useToast() {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used inside ToastProvider')
  return ctx
}

let _nextId = 1

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])

  const dismiss = useCallback((id) => {
    setToasts(prev => prev.filter(t => t.id !== id))
  }, [])

  const toast = useCallback(({ message, type = 'info', duration = 4000 }) => {
    const id = _nextId++
    setToasts(prev => [...prev, { id, message, type }])
    if (duration > 0) {
      setTimeout(() => dismiss(id), duration)
    }
    return id
  }, [dismiss])

  // Convenience helpers
  const success = useCallback((msg, opts = {}) => toast({ message: msg, type: 'success', ...opts }), [toast])
  const error   = useCallback((msg, opts = {}) => toast({ message: msg, type: 'error', duration: 6000, ...opts }), [toast])
  const info    = useCallback((msg, opts = {}) => toast({ message: msg, type: 'info', ...opts }), [toast])
  const warn    = useCallback((msg, opts = {}) => toast({ message: msg, type: 'warn', ...opts }), [toast])

  return (
    <ToastContext.Provider value={{ toast, success, error, info, warn, dismiss }}>
      {children}
      <ToastContainer toasts={toasts} dismiss={dismiss} />
    </ToastContext.Provider>
  )
}

// ── Toast Container ──────────────────────────────────────────────────────────

const ICONS = {
  success: '✓',
  error:   '✕',
  warn:    '⚠',
  info:    'ℹ',
}

const COLORS = {
  success: 'bg-green-600',
  error:   'bg-red-600',
  warn:    'bg-amber-500',
  info:    'bg-blue-600',
}

function ToastContainer({ toasts, dismiss }) {
  if (toasts.length === 0) return null
  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none">
      {toasts.map(t => (
        <div
          key={t.id}
          className={`flex items-start gap-3 px-4 py-3 rounded-lg shadow-lg text-white text-sm pointer-events-auto
                      animate-slide-in ${COLORS[t.type] ?? COLORS.info}`}
        >
          <span className="font-bold shrink-0 mt-0.5">{ICONS[t.type]}</span>
          <span className="flex-1">{t.message}</span>
          <button
            onClick={() => dismiss(t.id)}
            className="shrink-0 opacity-70 hover:opacity-100 transition-opacity text-lg leading-none"
          >
            ×
          </button>
        </div>
      ))}
    </div>
  )
}
