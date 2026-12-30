import { useEffect, useState } from 'react'
import { useLocation } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, KeyRound, RotateCw, ShieldOff } from 'lucide-react'
import { api, errorMessage, setToken } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ago, date, parseTs } from '../lib/format'
import type { ApiKey, TokenOut } from '../lib/types'
import { PageHeader, SectionTitle } from '../components/ui/Page'
import { Button } from '../components/ui/Button'
import { ConfirmDialog, Dialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Status, Tag } from '../components/ui/Feedback'
import { Checkbox, Field, Input, PasswordInput } from '../components/ui/Field'
import { useToast } from '../components/ui/Toast'

export default function ProfilePage() {
  const { user } = useAuth()
  const loc = useLocation()
  useEffect(() => { if (loc.hash === '#api-keys') document.getElementById('api-keys')?.scrollIntoView?.() }, [loc.hash])
  if (!user) return null
  return (
    <div className="space-y-12 animate-fade-up">
      <PageHeader eyebrow="Account" title="Profile" lede={<>{user.email} · <span className="uppercase tracking-wide">{user.role}</span> · member since {date(user.created_at, false)}</>} />
      <div className="grid gap-12 lg:grid-cols-2">
        <NameForm />
        <PasswordForm />
      </div>
      <ApiKeys />
    </div>
  )
}

function NameForm() {
  const { user, refresh } = useAuth()
  const toast = useToast()
  const [name, setName] = useState(user?.full_name ?? '')
  const save = useMutation({ mutationFn: () => api('/auth/me', { method: 'PATCH', body: { full_name: name.trim() } }), onSuccess: async () => { await refresh(); toast({ tone: 'success', title: 'Profile saved' }) }, onError: (e) => toast({ tone: 'error', title: 'Could not save', body: errorMessage(e) }) })
  return (
    <section aria-labelledby="name-h" className="space-y-4">
      <SectionTitle id="name-h">Display name</SectionTitle>
      <Field label="Full name">{(p) => <Input {...p} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}</Field>
      <Button onClick={() => save.mutate()} loading={save.isPending} disabled={name.trim() === (user?.full_name ?? '')}>Save</Button>
    </section>
  )
}

function PasswordForm() {
  const toast = useToast()
  const [f, setF] = useState({ current: '', next: '', confirm: '' })
  const [err, setErr] = useState<Record<string, string>>({})
  const change = useMutation({
    mutationFn: () => api<TokenOut>('/auth/change-password', { body: { current_password: f.current, new_password: f.next } }),
    // The server ends every older session and returns a new token for this one.
    onSuccess: (t) => { setToken(t.access_token); setF({ current: '', next: '', confirm: '' }); toast({ tone: 'success', title: 'Password changed', body: 'Other signed-in sessions have been ended.' }) },
    onError: (e) => setErr({ form: errorMessage(e) }),
  })
  const submit = () => {
    const e: Record<string, string> = {}
    if (!f.current) e.current = 'Enter your current password'
    if (f.next.length < 10) e.next = 'At least 10 characters'
    if (f.next !== f.confirm) e.confirm = 'Passwords do not match'
    setErr(e)
    if (!Object.keys(e).length) change.mutate()
  }
  return (
    <section aria-labelledby="pw-h" className="space-y-4">
      <SectionTitle id="pw-h">Password</SectionTitle>
      <Field label="Current password" error={err.current}>{(p) => <PasswordInput {...p} autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} />}</Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="New password" error={err.next}>{(p) => <PasswordInput {...p} autoComplete="new-password" value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} />}</Field>
        <Field label="Confirm" error={err.confirm}>{(p) => <PasswordInput {...p} autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} />}</Field>
      </div>
      {err.form && <Notice tone="bad">{err.form}</Notice>}
      <Button onClick={submit} loading={change.isPending}>Change password</Button>
    </section>
  )
}

function keyState(k: ApiKey): string {
  if (k.revoked_at) return 'revoked'
  const left = parseTs(k.expires_at).getTime() - Date.now()
  if (left <= 0) return 'expired'
  return left < 7 * 86400_000 ? 'expiring' : 'active'
}

function ApiKeys() {
  const qc = useQueryClient()
  const toast = useToast()
  const keys = useQuery({ queryKey: ['api-keys'], queryFn: () => api<ApiKey[]>('/api-keys') })
  const scopes = useQuery({ queryKey: ['scopes'], queryFn: () => api<{ available: string[] }>('/api-keys/scopes'), staleTime: Infinity })
  const [createOpen, setCreateOpen] = useState(false)
  const [secret, setSecret] = useState<{ value: string; name: string } | null>(null)
  const [action, setAction] = useState<{ key: ApiKey; kind: 'rotate' | 'revoke' } | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ['api-keys'] })
  const act = useMutation({
    mutationFn: ({ key, kind }: { key: ApiKey; kind: 'rotate' | 'revoke' }) => api<{ key?: string; api_key?: ApiKey }>(`/api-keys/${key.id}/${kind}`, { method: 'POST' }),
    onSuccess: (r, v) => { refresh(); setAction(null); if (v.kind === 'rotate' && r.key) setSecret({ value: r.key, name: v.key.name }); else toast({ tone: 'success', title: 'Key revoked', body: 'It stops working immediately.' }) },
    onError: (e) => toast({ tone: 'error', title: 'Action failed', body: errorMessage(e) }),
  })
  return (
    <section id="api-keys" aria-labelledby="keys-h" className="scroll-mt-24 border-t border-rule pt-8">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl">
          <h2 id="keys-h" className="display text-[24px] text-ink">API keys</h2>
          <p className="mt-1 text-[13.5px] text-ink-2">For the REST API, the MCP server and A2A clients. Keys are scoped, expire, and can be rotated or revoked. NexusAI stores only a keyed hash; the full key is shown once.</p>
        </div>
        <Button variant="primary" icon={<KeyRound size={15} />} onClick={() => setCreateOpen(true)}>Create key</Button>
      </div>
      {keys.isLoading ? <LoadingBlock /> : keys.error ? <ErrorState error={keys.error} /> : keys.data!.length === 0 ? <EmptyState title="No API keys">Create one to connect Claude Desktop through MCP, or an A2A agent.</EmptyState> : (
        <div className="overflow-x-auto">
          <table className="ledger w-full text-[13px]">
            <thead><tr><th>Name</th><th>Key</th><th>Scopes</th><th>Status</th><th>Expires</th><th>Last used</th><th className="!text-right">Limit</th><th /></tr></thead>
            <tbody>
              {keys.data!.map((k) => {
                const st = keyState(k)
                return (
                  <tr key={k.id}>
                    <td className="font-medium text-ink">{k.name}{k.rotated_from_id && <div className="text-[11.5px] font-normal text-ink-3">rotated from #{k.rotated_from_id}</div>}</td>
                    <td className="font-mono text-[12px] text-ink-2">{k.key_prefix}…</td>
                    <td><div className="flex max-w-[320px] flex-wrap gap-1">{k.scopes.map((s) => <Tag key={s}>{s}</Tag>)}</div></td>
                    <td><Status value={st} />{k.revoke_reason && <div className="text-[11.5px] text-ink-3">{k.revoke_reason}</div>}</td>
                    <td className="text-ink-2" title={date(k.expires_at)}>{date(k.expires_at, false)}</td>
                    <td className="text-ink-2">{k.last_used_at ? ago(k.last_used_at) : 'never'}</td>
                    <td className="tnum text-right text-ink-2">{k.rate_limit_per_minute}/min</td>
                    <td className="whitespace-nowrap text-right">
                      {!k.revoked_at && <>
                        <Button size="sm" variant="ghost" icon={<RotateCw size={13} />} onClick={() => setAction({ key: k, kind: 'rotate' })}>Rotate</Button>
                        <Button size="sm" variant="ghost" icon={<ShieldOff size={13} />} onClick={() => setAction({ key: k, kind: 'revoke' })}>Revoke</Button>
                      </>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {createOpen && <CreateKey scopes={scopes.data?.available ?? []} onClose={() => setCreateOpen(false)} onCreated={(key, name) => { setCreateOpen(false); refresh(); setSecret({ value: key, name }) }} />}
      {secret && <SecretDialog value={secret.value} name={secret.name} onClose={() => setSecret(null)} />}
      <ConfirmDialog open={!!action} onClose={() => setAction(null)} onConfirm={() => action && act.mutate(action)} loading={act.isPending} danger={action?.kind === 'revoke'}
        title={action?.kind === 'rotate' ? `Rotate “${action?.key.name}”?` : `Revoke “${action?.key.name}”?`} confirmLabel={action?.kind === 'rotate' ? 'Rotate key' : 'Revoke key'}>
        {action?.kind === 'rotate' ? 'A new key with the same scopes is issued. The old key keeps working for a short grace period, then stops — update your clients.' : 'Any MCP server, A2A client or script using this key stops working immediately. This cannot be undone.'}
      </ConfirmDialog>
    </section>
  )
}

const PRESETS: [string, string[]][] = [
  ['MCP (read + ask)', ['datasets:read', 'documents:read', 'rag:query', 'ml:read', 'ml:predict', 'reports:read', 'reports:write']],
  ['A2A agent', ['agents:run', 'agents:read', 'datasets:read', 'documents:read', 'rag:query', 'ml:read', 'ml:predict', 'reports:read', 'reports:write']],
  ['Read only', ['datasets:read', 'documents:read', 'ml:read', 'agents:read', 'reports:read']],
]

function CreateKey({ scopes, onClose, onCreated }: { scopes: string[]; onClose: () => void; onCreated: (key: string, name: string) => void }) {
  const [name, setName] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const [days, setDays] = useState('90')
  const [limit, setLimit] = useState('60')
  const [err, setErr] = useState<Record<string, string>>({})
  const create = useMutation({
    mutationFn: () => api<{ key: string }>('/api-keys', { body: { name: name.trim(), scopes: chosen, expires_in_days: Number(days), rate_limit_per_minute: Number(limit) } }),
    onSuccess: (r) => onCreated(r.key, name.trim()),
    onError: (e) => setErr({ form: errorMessage(e) }),
  })
  const submit = () => {
    const e: Record<string, string> = {}
    if (!name.trim()) e.name = 'Name the key after where it is used'
    if (!chosen.length) e.scopes = 'Choose at least one scope'
    if (!(Number(days) >= 1 && Number(days) <= 365)) e.days = '1 to 365 days'
    if (!(Number(limit) >= 1 && Number(limit) <= 600)) e.limit = '1 to 600 per minute'
    setErr(e)
    if (!Object.keys(e).length) create.mutate()
  }
  return (
    <Dialog open onClose={onClose} title="Create API key" footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={submit} loading={create.isPending}>Create key</Button></>}>
      <div className="space-y-4">
        <Field label="Name" error={err.name}>{(p) => <Input {...p} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} placeholder="e.g. Claude Desktop (laptop)" autoFocus />}</Field>
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Scopes</legend>
          <div className="mb-2 flex flex-wrap gap-2 text-[12px]">{PRESETS.map(([label, s]) => <button key={label} type="button" className="link" onClick={() => setChosen(s.filter((x) => scopes.includes(x)))}>{label}</button>)}</div>
          <div className="grid grid-cols-2 gap-1.5">{scopes.map((s) => <Checkbox key={s} label={<span className="font-mono text-[12px]">{s}</span>} checked={chosen.includes(s)} onChange={(e) => setChosen(e.target.checked ? [...chosen, s] : chosen.filter((x) => x !== s))} />)}</div>
          {err.scopes && <p className="mt-1 text-[12px] text-bad">{err.scopes}</p>}
        </fieldset>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Expires in (days)" error={err.days}>{(p) => <Input {...p} type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} />}</Field>
          <Field label="Rate limit / minute" error={err.limit}>{(p) => <Input {...p} type="number" min={1} max={600} value={limit} onChange={(e) => setLimit(e.target.value)} />}</Field>
        </div>
        {err.form && <Notice tone="bad">{err.form}</Notice>}
      </div>
    </Dialog>
  )
}

function SecretDialog({ value, name, onClose }: { value: string; name: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => { await navigator.clipboard?.writeText(value); setCopied(true) }
  return (
    <Dialog open onClose={onClose} title={`Key for “${name}”`} footer={<Button variant="primary" onClick={onClose}>I have stored it</Button>}>
      <Notice tone="warn" title="Copy it now">This is the only time the full key is shown. NexusAI keeps only a hash and cannot show it again.</Notice>
      <div className="mt-4 flex items-center gap-2">
        <code className="block flex-1 select-all break-all rounded-[var(--radius-md)] border border-rule bg-wash px-3 py-2 font-mono text-[12.5px] text-ink" data-testid="new-key">{value}</code>
        <Button size="sm" icon={copied ? <Check size={14} /> : <Copy size={14} />} onClick={copy}>{copied ? 'Copied' : 'Copy'}</Button>
      </div>
    </Dialog>
  )
}
