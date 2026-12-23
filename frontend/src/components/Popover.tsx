import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

/** Disclosure popover: button toggles; Esc and outside click close; focus returns to the trigger. */
export function Popover({ trigger, label, children, align = 'right', width = 'w-80' }: {
  trigger: (open: boolean) => ReactNode
  label: string
  children: (close: () => void) => ReactNode
  align?: 'left' | 'right'
  width?: string
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const btn = useRef<HTMLButtonElement>(null)
  const id = useId()
  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => !root.current?.contains(e.target as Node) && setOpen(false)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        btn.current?.focus()
      }
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  return (
    <div ref={root} className="relative">
      <button ref={btn} type="button" aria-label={label} aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}
        className="inline-flex h-9 items-center gap-2 rounded-[var(--radius-md)] px-2 text-ink-2 transition-colors duration-150 hover:bg-wash hover:text-ink aria-expanded:bg-wash aria-expanded:text-ink">
        {trigger(open)}
      </button>
      {open && (
        <div id={id} className={`absolute top-[calc(100%+8px)] z-40 ${align === 'right' ? 'right-0' : 'left-0'} ${width} max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-[var(--radius-lg)] border border-rule bg-sheet shadow-[0_18px_40px_-18px_rgba(21,25,31,0.35)] animate-fade-up`}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  )
}
