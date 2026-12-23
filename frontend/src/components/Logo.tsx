/** NexusAI mark: an "N" drawn as two ledger rules joined by a diagonal, with a signal node where evidence meets. */
export function LogoMark({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden focusable="false">
      <rect x="0.75" y="0.75" width="30.5" height="30.5" rx="7" fill="#15191f" />
      <path d="M9.5 23V9l13 14V9" fill="none" stroke="#f6f4ef" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="22.5" cy="9" r="2.6" fill="#3fa39b" stroke="#15191f" strokeWidth="1.2" />
    </svg>
  )
}

export function Logo() {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark />
      <span className="flex items-baseline gap-1.5">
        <span className="display text-[21px] leading-none tracking-[-0.01em] text-ink">Nexus</span>
        <span className="font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-petrol">AI</span>
      </span>
    </span>
  )
}
