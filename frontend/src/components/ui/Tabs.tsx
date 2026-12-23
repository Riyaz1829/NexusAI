import { useRef, type KeyboardEvent } from 'react'

/** Underline tabs with roving focus (Arrow keys / Home / End), per WAI-ARIA tabs pattern. */
export function Tabs<T extends string>({ tabs, value, onChange, label }: {
  tabs: { id: T; label: string; count?: number }[]
  value: T
  onChange: (v: T) => void
  label: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const onKey = (e: KeyboardEvent, i: number) => {
    const n = tabs.length
    const to = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i - 1 + n) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1
    if (to < 0) return
    e.preventDefault()
    refs.current[to]?.focus()
    onChange(tabs[to].id)
  }
  return (
    <div role="tablist" aria-label={label} className="flex gap-6 overflow-x-auto border-b border-rule">
      {tabs.map((t, i) => {
        const active = t.id === value
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[i] = el
            }}
            role="tab"
            type="button"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={`relative -mb-px whitespace-nowrap pb-2.5 pt-1 text-sm transition-colors duration-200 ${active ? 'text-ink' : 'text-ink-3 hover:text-ink-2'}`}
          >
            {t.label}
            {t.count !== undefined && <span className="ml-1.5 font-mono text-[11px] text-ink-3">{t.count}</span>}
            <span aria-hidden className={`absolute inset-x-0 bottom-0 h-[2px] origin-left bg-petrol transition-transform duration-200 ease-[var(--ease-out-soft)] ${active ? 'scale-x-100' : 'scale-x-0'}`} />
          </button>
        )
      })}
    </div>
  )
}
