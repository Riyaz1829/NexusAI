import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { Button } from './Button'

/** Native <dialog>: focus trap, Esc to close and inert background come from the platform. */
export function Dialog({ open, onClose, title, children, footer, wide }: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal?.()
    if (!open && d.open) d.close?.()
  }, [open])
  if (!open) return null
  return (
    <dialog
      ref={ref}
      open={typeof HTMLDialogElement === 'undefined' || !HTMLDialogElement.prototype.showModal ? true : undefined}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => e.target === ref.current && onClose()}
      aria-labelledby="dialog-title"
      className={`m-auto w-[calc(100%-2rem)] ${wide ? 'max-w-3xl' : 'max-w-md'} rounded-[var(--radius-lg)] border border-rule bg-sheet p-0 text-ink shadow-[0_24px_60px_-20px_rgba(21,25,31,0.35)] backdrop:bg-[rgba(21,25,31,0.35)] backdrop:backdrop-blur-[1px] animate-fade-up`}
    >
      <div className="flex items-start justify-between gap-4 border-b border-rule px-5 py-4">
        <h2 id="dialog-title" className="display text-lg">
          {title}
        </h2>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-ink-3 transition-colors hover:bg-wash hover:text-ink">
          <X size={16} />
        </button>
      </div>
      <div className="max-h-[70vh] overflow-auto px-5 py-4 text-sm text-ink-2">{children}</div>
      {footer && <div className="flex justify-end gap-2 border-t border-rule px-5 py-3">{footer}</div>}
    </dialog>
  )
}

export function ConfirmDialog({ open, onClose, onConfirm, title, children, confirmLabel = 'Confirm', danger, loading }: {
  open: boolean
  onClose: () => void
  onConfirm: () => void
  title: string
  children: ReactNode
  confirmLabel?: string
  danger?: boolean
  loading?: boolean
}) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            Cancel
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm} loading={loading} autoFocus>
            {confirmLabel}
          </Button>
        </>
      }
    >
      {children}
    </Dialog>
  )
}
