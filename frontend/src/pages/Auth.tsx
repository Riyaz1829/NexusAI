import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { useAuth } from '../lib/auth'
import { errorMessage } from '../lib/api'
import { Logo } from '../components/Logo'
import { Button } from '../components/ui/Button'
import { Field, Input } from '../components/ui/Field'
import { Notice } from '../components/ui/Feedback'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function AuthLayout({ title, lede, children, footer }: { title: string; lede: string; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <aside className="relative hidden overflow-hidden border-r border-rule bg-ink px-12 py-10 text-paper lg:flex lg:flex-col">
        <div className="[&_.text-ink]:text-paper"><Logo /></div>
        <div className="mt-auto max-w-md">
          <div className="eyebrow mb-4 !text-[#9aa3ad]">Evidence-grounded intelligence</div>
          <p className="display text-[34px] leading-[1.15]">
            Numbers computed, not guessed. Answers cited to the page. Agents that ask before they act.
          </p>
          <ul className="mt-10 space-y-3 border-t border-[#2a3038] pt-6 text-[13.5px] text-[#c9ced4]">
            <li className="flex gap-3"><span className="font-mono text-signal">01</span>Profile, clean and version datasets; summaries are checked against computed statistics.</li>
            <li className="flex gap-3"><span className="font-mono text-signal">02</span>Ask your documents; every citation is verified against retrieved passages.</li>
            <li className="flex gap-3"><span className="font-mono text-signal">03</span>Train, compare and register models with full lineage.</li>
            <li className="flex gap-3"><span className="font-mono text-signal">04</span>Delegate to agents over MCP and A2A, with human approval for consequential steps.</li>
          </ul>
        </div>
        <svg aria-hidden className="pointer-events-none absolute -right-24 top-24 opacity-[0.07]" width="520" height="520" viewBox="0 0 32 32">
          <path d="M9.5 23V9l13 14V9" fill="none" stroke="#f6f4ef" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </aside>
      <section className="flex flex-col px-6 py-10 sm:px-12">
        <div className="lg:hidden"><Logo /></div>
        <div className="m-auto w-full max-w-sm animate-fade-up">
          <h1 className="display text-[32px] leading-tight text-ink">{title}</h1>
          <p className="mt-2 text-ink-2">{lede}</p>
          <div className="mt-8">{children}</div>
          <div className="mt-8 border-t border-rule pt-5 text-sm text-ink-2">{footer}</div>
        </div>
      </section>
    </div>
  )
}

export function LoginPage() {
  const { login, user } = useAuth()
  const nav = useNavigate()
  const loc = useLocation() as { state?: { from?: string } }
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to={loc.state?.from ?? '/'} replace />
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const v: Record<string, string> = {}
    if (!EMAIL.test(email)) v.email = 'Enter a valid email address'
    if (!password) v.password = 'Enter your password'
    setErrors(v)
    if (Object.keys(v).length) return
    setBusy(true)
    setError(null)
    try {
      await login(email.trim(), password)
      nav(loc.state?.from ?? '/', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <AuthLayout title="Sign in" lede="Use the account your administrator created, or register as an analyst."
      footer={<>No account yet? <Link to="/register" className="link">Create one</Link></>}>
      <form onSubmit={submit} noValidate className="space-y-4">
        {error && <Notice tone="bad" title="Sign-in failed">{error}</Notice>}
        <Field label="Email" error={errors.email}>
          {(p) => <Input {...p} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />}
        </Field>
        <Field label="Password" error={errors.password}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <Button type="submit" variant="primary" className="w-full" loading={busy}>Sign in</Button>
      </form>
    </AuthLayout>
  )
}

export function RegisterPage() {
  const { register, user } = useAuth()
  const nav = useNavigate()
  const [f, setF] = useState({ name: '', email: '', password: '', confirm: '' })
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to="/" replace />
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const v: Record<string, string> = {}
    if (!EMAIL.test(f.email)) v.email = 'Enter a valid email address'
    if (f.password.length < 10) v.password = 'Use at least 10 characters'
    else if (new TextEncoder().encode(f.password).length > 72) v.password = 'At most 72 bytes'
    if (f.confirm !== f.password) v.confirm = 'Passwords do not match'
    setErrors(v)
    if (Object.keys(v).length) return
    setBusy(true)
    setError(null)
    try {
      await register(f.email.trim(), f.password, f.name.trim())
      nav('/', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <AuthLayout title="Create an analyst account" lede="New accounts get the Analyst role. Administrators can change roles later."
      footer={<>Already registered? <Link to="/login" className="link">Sign in</Link></>}>
      <form onSubmit={submit} noValidate className="space-y-4">
        {error && <Notice tone="bad" title="Registration failed">{error}</Notice>}
        <Field label="Full name" hint="Optional">
          {(p) => <Input {...p} autoComplete="name" value={f.name} onChange={set('name')} maxLength={200} />}
        </Field>
        <Field label="Email" error={errors.email} required>
          {(p) => <Input {...p} type="email" autoComplete="email" value={f.email} onChange={set('email')} />}
        </Field>
        <Field label="Password" error={errors.password} hint="At least 10 characters" required>
          {(p) => <Input {...p} type="password" autoComplete="new-password" value={f.password} onChange={set('password')} />}
        </Field>
        <Field label="Confirm password" error={errors.confirm} required>
          {(p) => <Input {...p} type="password" autoComplete="new-password" value={f.confirm} onChange={set('confirm')} />}
        </Field>
        <Button type="submit" variant="primary" className="w-full" loading={busy}>Create account</Button>
      </form>
    </AuthLayout>
  )
}
