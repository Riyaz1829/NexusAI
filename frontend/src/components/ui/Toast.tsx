import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { CheckCircle2, OctagonX, Info, X } from 'lucide-react'

type Tone = 'success' | 'error' | 'info'
interface Toast { id: number; tone: Tone; title: string; body?: string }
const Ctx = createContext<(t: Omit<Toast, 'id'>) => void>(() => {})

let seq = 0
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const dismiss = useCallback((id: number) => setItems((xs) => xs.filter((x) => x.id !== id)), [])
  const push = useCallback(
    (t: Omit<Toast, 'id'>) => {
      const id = ++seq
      setItems((xs) => [...xs.slice(-3), { ...t, id }])
      setTimeout(() => dismiss(id), t.tone === 'error' ? 8000 : 4500)
    },
    [dismiss],
  )
  const icon = { success: <CheckCircle2 size={16} className="text-good" />, error: <OctagonX size={16} className="text-bad" />, info: <Info size={16} className="text-petrol" /> }
  return (
    <Ctx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} role={t.tone === 'error' ? 'alert' : 'status'}
            className="pointer-events-auto flex items-start gap-3 rounded-[var(--radius-md)] border border-rule bg-sheet px-4 py-3 shadow-[0_12px_30px_-12px_rgba(21,25,31,0.3)] animate-fade-up">
            <span className="mt-0.5" aria-hidden>{icon[t.tone]}</span>
            <div className="flex-1 text-sm">
              <div className="font-medium text-ink">{t.title}</div>
              {t.body && <div className="text-ink-2">{t.body}</div>}
            </div>
            <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-ink-3 hover:text-ink">
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  )
}
export const useToast = () => useContext(Ctx)
