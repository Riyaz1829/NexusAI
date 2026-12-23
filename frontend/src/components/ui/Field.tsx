import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'

const control =
  'w-full rounded-[var(--radius-md)] border bg-sheet px-3 text-sm text-ink placeholder:text-ink-3 ' +
  'transition-[border-color,box-shadow] duration-150 outline-none ' +
  'focus:border-petrol focus:shadow-[0_0_0_3px_var(--color-petrol-wash)] disabled:bg-wash disabled:text-ink-3'

export function Field({ label, hint, error, children, id, required }: {
  label: string
  hint?: ReactNode
  error?: string | null
  children: (props: { id: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }) => ReactNode
  id?: string
  required?: boolean
}) {
  const auto = useId()
  const fid = id ?? auto
  const desc = error ? `${fid}-err` : hint ? `${fid}-hint` : undefined
  return (
    <div className="space-y-1.5">
      <label htmlFor={fid} className="block text-[13px] font-medium text-ink-2">
        {label}
        {required && <span className="text-bad"> *</span>}
      </label>
      {children({ id: fid, 'aria-invalid': error ? true : undefined, 'aria-describedby': desc })}
      {error ? (
        <p id={`${fid}-err`} className="text-[12px] text-bad">
          {error}
        </p>
      ) : hint ? (
        <p id={`${fid}-hint`} className="text-[12px] text-ink-3">
          {hint}
        </p>
      ) : null}
    </div>
  )
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className = '', ...p }, ref) {
  return <input ref={ref} className={`${control} h-9 ${p['aria-invalid'] ? 'border-bad' : 'border-rule-strong'} ${className}`} {...p} />
})

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea({ className = '', ...p }, ref) {
  return <textarea ref={ref} className={`${control} py-2 leading-relaxed ${p['aria-invalid'] ? 'border-bad' : 'border-rule-strong'} ${className}`} {...p} />
})

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(function Select({ className = '', children, ...p }, ref) {
  return (
    <select ref={ref} className={`${control} h-9 appearance-none bg-[length:12px] bg-[right_10px_center] bg-no-repeat pr-8 border-rule-strong ${className}`}
      style={{ backgroundImage: "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12'%3E%3Cpath d='M3 4.5 6 7.5 9 4.5' fill='none' stroke='%237a808a' stroke-width='1.5'/%3E%3C/svg%3E\")" }}
      {...p}>
      {children}
    </select>
  )
})

export function Checkbox({ label, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-ink-2 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50">
      <input type="checkbox" className="h-4 w-4 rounded-[3px] accent-[var(--color-petrol)]" {...p} />
      {label}
    </label>
  )
}
