import type { ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, CircleDashed, Clock, Loader2, OctagonX, PauseCircle, Ban } from 'lucide-react'

export function Spinner({ size = 16, className = '' }: { size?: number; className?: string }) {
  return <Loader2 size={size} className={`animate-spin ${className}`} aria-hidden />
}

export function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden />
}

export function LoadingBlock({ rows = 4, label = 'Loading' }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="space-y-3 py-2">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className={`h-4 ${i % 3 === 2 ? 'w-2/3' : 'w-full'}`} />
      ))}
    </div>
  )
}

export function EmptyState({ title, children, action, icon }: { title: string; children?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 border-y border-dashed border-rule-strong px-1 py-10">
      {icon && <div className="text-ink-3">{icon}</div>}
      <h3 className="display text-xl text-ink">{title}</h3>
      {children && <div className="max-w-prose text-ink-2">{children}</div>}
      {action}
    </div>
  )
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : String(error)
  return (
    <div role="alert" className="flex items-start gap-3 rounded-[var(--radius-md)] border border-[color-mix(in_srgb,var(--color-bad)_30%,transparent)] bg-bad-wash px-4 py-3 text-sm">
      <OctagonX size={16} className="mt-0.5 shrink-0 text-bad" aria-hidden />
      <div className="flex-1">
        <div className="font-medium text-bad">Could not load this</div>
        <div className="text-ink-2">{msg}</div>
      </div>
      {retry && (
        <button type="button" className="link text-sm" onClick={retry}>
          Retry
        </button>
      )}
    </div>
  )
}

export function Notice({ tone = 'info', children, title }: { tone?: 'info' | 'warn' | 'good' | 'bad'; children: ReactNode; title?: string }) {
  const map = {
    info: ['bg-petrol-wash', 'text-petrol', CircleDashed],
    warn: ['bg-warn-wash', 'text-warn', AlertTriangle],
    good: ['bg-good-wash', 'text-good', CheckCircle2],
    bad: ['bg-bad-wash', 'text-bad', OctagonX],
  } as const
  const [bg, fg, Icon] = map[tone]
  return (
    <div className={`flex gap-3 rounded-[var(--radius-md)] ${bg} px-4 py-3 text-sm`} role={tone === 'bad' ? 'alert' : 'note'}>
      <Icon size={16} className={`mt-0.5 shrink-0 ${fg}`} aria-hidden />
      <div className="text-ink-2">
        {title && <div className={`font-medium ${fg}`}>{title}</div>}
        {children}
      </div>
    </div>
  )
}

type Tone = 'good' | 'warn' | 'bad' | 'busy' | 'idle' | 'muted'
const STATUS: Record<string, [Tone, string]> = {
  indexed: ['good', 'Indexed'],
  ready: ['good', 'Ready'],
  completed: ['good', 'Completed'],
  approved: ['good', 'Approved'],
  active: ['good', 'Active'],
  answered: ['good', 'Answered'],
  completed_with_errors: ['warn', 'Completed with errors'],
  awaiting_approval: ['warn', 'Awaiting approval'],
  pending: ['warn', 'Pending'],
  partial: ['warn', 'Partial'],
  not_found: ['muted', 'Not found'],
  expiring: ['warn', 'Expiring'],
  failed: ['bad', 'Failed'],
  corrupted: ['bad', 'Corrupted'],
  rejected: ['bad', 'Rejected'],
  revoked: ['bad', 'Revoked'],
  expired: ['muted', 'Expired'],
  cancelled: ['muted', 'Cancelled'],
  canceled: ['muted', 'Cancelled'],
  skipped: ['muted', 'Skipped'],
  inactive: ['muted', 'Inactive'],
  uploaded: ['busy', 'Uploaded'],
  extracting: ['busy', 'Extracting'],
  embedding: ['busy', 'Embedding'],
  reindexing: ['busy', 'Re-indexing'],
  deleting: ['busy', 'Deleting'],
  training: ['busy', 'Training'],
  queued: ['idle', 'Queued'],
  planning: ['busy', 'Planning'],
  running: ['busy', 'Running'],
  cancel_requested: ['busy', 'Cancelling'],
}

/** Status is never colour alone: icon + text label, colour as a third cue. */
export function Status({ value, label }: { value: string; label?: string }) {
  const [tone, text] = STATUS[value] ?? ['idle', value.replace(/_/g, ' ')]
  const cfg = {
    good: ['text-good', CheckCircle2],
    warn: ['text-warn', PauseCircle],
    bad: ['text-bad', OctagonX],
    busy: ['text-petrol', Loader2],
    idle: ['text-ink-3', Clock],
    muted: ['text-ink-3', Ban],
  } as const
  const [fg, Icon] = cfg[tone]
  return (
    <span className={`inline-flex items-center gap-1.5 text-[13px] font-medium ${fg}`}>
      <Icon size={14} className={tone === 'busy' ? 'animate-spin' : ''} aria-hidden />
      {label ?? text}
    </span>
  )
}

export function Tag({ children, tone = 'plain' }: { children: ReactNode; tone?: 'plain' | 'accent' }) {
  return (
    <span
      className={`inline-flex items-center rounded-[3px] border px-1.5 py-px font-mono text-[11px] leading-5 ${
        tone === 'accent' ? 'border-[color-mix(in_srgb,var(--color-petrol)_35%,transparent)] bg-petrol-wash text-petrol' : 'border-rule bg-sheet text-ink-2'
      }`}
    >
      {children}
    </span>
  )
}
