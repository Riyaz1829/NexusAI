import { useRef, useState, type DragEvent } from 'react'
import { UploadCloud } from 'lucide-react'
import { bytes } from '../../lib/format'

/** Keyboard-operable file picker with drag-and-drop. Validates extension and size before upload. */
export function DropZone({ accept, maxBytes, onFile, disabled, label, hint }: {
  accept: string[]
  maxBytes: number
  onFile: (f: File) => void
  disabled?: boolean
  label: string
  hint: string
}) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const take = (f: File | undefined) => {
    if (!f) return
    const ext = '.' + (f.name.split('.').pop() ?? '').toLowerCase()
    if (!accept.includes(ext)) return setError(`${f.name}: only ${accept.join(', ')} files are accepted`)
    if (f.size > maxBytes) return setError(`${f.name} is ${bytes(f.size)}; the limit is ${bytes(maxBytes)}`)
    if (f.size === 0) return setError(`${f.name} is empty`)
    setError(null)
    onFile(f)
  }
  const drop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (!disabled) take(e.dataTransfer.files[0])
  }
  return (
    <div>
      <button
        type="button"
        disabled={disabled}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={`group flex w-full items-center gap-4 rounded-[var(--radius-lg)] border border-dashed px-5 py-5 text-left transition-[border-color,background-color] duration-200 disabled:cursor-not-allowed disabled:opacity-50 ${
          over ? 'border-petrol bg-petrol-wash' : 'border-rule-strong bg-sheet hover:border-ink-3'
        }`}
      >
        <UploadCloud size={22} className={`shrink-0 transition-colors ${over ? 'text-petrol' : 'text-ink-3 group-hover:text-ink-2'}`} aria-hidden />
        <span>
          <span className="block text-sm font-medium text-ink">{label}</span>
          <span className="block text-[12px] text-ink-3">{hint}</span>
        </span>
      </button>
      <input
        ref={input}
        type="file"
        className="sr-only"
        tabIndex={-1}
        accept={accept.join(',')}
        onChange={(e) => {
          take(e.target.files?.[0])
          e.target.value = ''
        }}
        aria-label={label}
      />
      {error && (
        <p role="alert" className="mt-2 text-[12px] text-bad">
          {error}
        </p>
      )}
    </div>
  )
}
