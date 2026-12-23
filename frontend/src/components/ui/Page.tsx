import type { ReactNode } from 'react'

/** Page masthead: eyebrow, serif title, lede, actions on the right; a hairline below. */
export function PageHeader({ eyebrow, title, lede, actions }: { eyebrow: ReactNode; title: string; lede?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-col gap-4 border-b border-rule pb-6 md:flex-row md:items-end md:justify-between">
      <div className="max-w-2xl">
        <div className="eyebrow mb-2">{eyebrow}</div>
        <h1 className="display text-[34px] leading-[1.1] text-ink md:text-[40px]">{title}</h1>
        {lede && <p className="mt-3 text-[15px] leading-relaxed text-ink-2">{lede}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  )
}

export function SectionTitle({ children, aside, id }: { children: ReactNode; aside?: ReactNode; id?: string }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-4">
      <h2 id={id} className="display text-[21px] text-ink">
        {children}
      </h2>
      {aside && <div className="text-[13px] text-ink-3">{aside}</div>}
    </div>
  )
}

/** Label/value pair in a definition list - the ledger look instead of stat cards. */
export function Facts({ items, cols = 4 }: { items: [string, ReactNode][]; cols?: 2 | 3 | 4 | 5 }) {
  const grid = { 2: 'sm:grid-cols-2', 3: 'sm:grid-cols-3', 4: 'sm:grid-cols-2 lg:grid-cols-4', 5: 'sm:grid-cols-3 lg:grid-cols-5' }[cols]
  return (
    <dl className={`grid grid-cols-2 gap-x-6 gap-y-4 ${grid}`}>
      {items.map(([k, v]) => (
        <div key={k} className="border-l border-rule pl-3">
          <dt className="eyebrow">{k}</dt>
          <dd className="tnum mt-1 text-[15px] text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  )
}
