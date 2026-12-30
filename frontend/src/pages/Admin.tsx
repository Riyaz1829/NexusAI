import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { UserPlus } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { date } from '../lib/format'
import type { ApiKey, Role, User } from '../lib/types'
import { PageHeader } from '../components/ui/Page'
import { Button } from '../components/ui/Button'
import { ConfirmDialog, Dialog } from '../components/ui/Dialog'
import { ErrorState, LoadingBlock, Notice, Status, Tag } from '../components/ui/Feedback'
import { Field, Input, PasswordInput, Select } from '../components/ui/Field'
import { Tabs } from '../components/ui/Tabs'
import { useToast } from '../components/ui/Toast'

interface Audit { id: number; created_at: string; event_type: string; actor_type: string; actor_user_id: number | null; api_key_id: number | null; method: string | null; path: string | null; status_code: number | null; target_type: string | null; target_id: string | null; request_id: string | null; duration_ms: number | null; details?: unknown }

export default function AdminPage() {
  const [tab, setTab] = useState<'users' | 'keys' | 'audit' | 'maintenance'>('users')
  return (
    <div className="space-y-8 animate-fade-up">
      <PageHeader eyebrow="Administration" title="Administration"
        lede="Manage accounts and roles, revoke any API key, and inspect the audit trail. Administrators see resource metadata but not the contents of other users’ data." />
      <Tabs label="Administration sections" value={tab} onChange={setTab} tabs={[{ id: 'users', label: 'Users' }, { id: 'keys', label: 'API keys' }, { id: 'audit', label: 'Audit log' }, { id: 'maintenance', label: 'Maintenance' }]} />
      {tab === 'users' && <Users />}
      {tab === 'keys' && <Keys />}
      {tab === 'audit' && <AuditLog />}
      {tab === 'maintenance' && <Maintenance />}
    </div>
  )
}

function Users() {
  const { user: me } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const users = useQuery({ queryKey: ['admin-users'], queryFn: () => api<User[]>('/admin/users') })
  const [creating, setCreating] = useState(false)
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) => api<User>(`/admin/users/${id}`, { method: 'PATCH', body }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['admin-users'] }); toast({ tone: 'success', title: 'User updated' }) },
    onError: (e) => toast({ tone: 'error', title: 'Update failed', body: errorMessage(e) }),
  })
  if (users.isLoading) return <LoadingBlock />
  if (users.error) return <ErrorState error={users.error} />
  const analysts = users.data!.filter((u) => u.role === 'analyst')
  return (
    <div className="space-y-4">
      <div className="flex justify-end"><Button variant="primary" icon={<UserPlus size={15} />} onClick={() => setCreating(true)}>Add user</Button></div>
      <div className="overflow-x-auto">
        <table className="ledger w-full text-[13px]">
          <thead><tr><th>User</th><th>Role</th><th>Workspace</th><th>Status</th><th>Created</th><th /></tr></thead>
          <tbody>
            {users.data!.map((u) => (
              <tr key={u.id}>
                <td><div className="font-medium text-ink">{u.full_name || '—'}</div><div className="text-[12px] text-ink-3">{u.email} · #{u.id}</div></td>
                <td>
                  <label className="sr-only" htmlFor={`role-${u.id}`}>Role for {u.email}</label>
                  <select id={`role-${u.id}`} value={u.role} disabled={u.id === me?.id || patch.isPending}
                    onChange={(e) => { const role = e.target.value as Role; if (role === 'viewer' && !analysts.length) return toast({ tone: 'error', title: 'A viewer must be attached to an analyst workspace' }); patch.mutate({ id: u.id, body: role === 'viewer' ? { role, viewer_of_id: analysts.find((a) => a.id !== u.id)?.id } : { role } }) }}
                    className="h-8 rounded-[var(--radius-md)] border border-rule-strong bg-sheet px-2 text-[13px] disabled:opacity-60">
                    <option value="admin">admin</option><option value="analyst">analyst</option><option value="viewer">viewer</option>
                  </select>
                </td>
                <td className="text-ink-2">{u.role === 'viewer' ? <>reads #{u.viewer_of_id}</> : 'own'}</td>
                <td><Status value={u.is_active ? 'active' : 'inactive'} /></td>
                <td className="text-ink-2">{date(u.created_at, false)}</td>
                <td className="text-right">{u.id !== me?.id && <Button size="sm" variant="ghost" onClick={() => patch.mutate({ id: u.id, body: { is_active: !u.is_active } })}>{u.is_active ? 'Deactivate' : 'Reactivate'}</Button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {creating && <CreateUser analysts={analysts} onClose={() => setCreating(false)} />}
    </div>
  )
}

function CreateUser({ analysts, onClose }: { analysts: User[]; onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [f, setF] = useState({ email: '', full_name: '', password: '', role: 'analyst' as Role, viewer_of_id: '' })
  const [err, setErr] = useState<Record<string, string>>({})
  const create = useMutation({
    mutationFn: () => api('/admin/users', { body: { ...f, viewer_of_id: f.role === 'viewer' ? Number(f.viewer_of_id) : null } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['admin-users'] }); toast({ tone: 'success', title: 'User created' }); onClose() },
    onError: (e) => setErr({ form: errorMessage(e) }),
  })
  const submit = () => {
    const e: Record<string, string> = {}
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.email)) e.email = 'Valid email required'
    if (f.password.length < 10) e.password = 'At least 10 characters'
    if (f.role === 'viewer' && !f.viewer_of_id) e.viewer = 'Choose the analyst workspace this viewer can read'
    setErr(e)
    if (!Object.keys(e).length) create.mutate()
  }
  return (
    <Dialog open onClose={onClose} title="Add user" footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={submit} loading={create.isPending}>Create user</Button></>}>
      <div className="space-y-4">
        <Field label="Email" error={err.email}>{(p) => <Input {...p} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
        <Field label="Full name">{(p) => <Input {...p} value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />}</Field>
        <Field label="Initial password" error={err.password} hint="Share it securely; the user should change it">{(p) => <PasswordInput {...p} autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />}</Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Role">{(p) => <Select {...p} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}><option>analyst</option><option>viewer</option><option>admin</option></Select>}</Field>
          {f.role === 'viewer' && <Field label="Reads workspace of" error={err.viewer}>{(p) => <Select {...p} value={f.viewer_of_id} onChange={(e) => setF({ ...f, viewer_of_id: e.target.value })}><option value="">Choose…</option>{analysts.map((a) => <option key={a.id} value={a.id}>{a.email}</option>)}</Select>}</Field>}
        </div>
        {err.form && <Notice tone="bad">{err.form}</Notice>}
      </div>
    </Dialog>
  )
}

function Keys() {
  const qc = useQueryClient()
  const toast = useToast()
  const [target, setTarget] = useState<ApiKey | null>(null)
  const keys = useQuery({ queryKey: ['admin-keys'], queryFn: () => api<ApiKey[]>('/admin/api-keys') })
  const revoke = useMutation({
    mutationFn: (id: number) => api(`/admin/api-keys/${id}/revoke`, { method: 'POST' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['admin-keys'] }); setTarget(null); toast({ tone: 'success', title: 'Key revoked' }) },
    onError: (e) => toast({ tone: 'error', title: 'Revoke failed', body: errorMessage(e) }),
  })
  if (keys.isLoading) return <LoadingBlock />
  if (keys.error) return <ErrorState error={keys.error} />
  return (
    <div className="overflow-x-auto">
      <table className="ledger w-full text-[13px]">
        <thead><tr><th>Key</th><th>Owner</th><th>Scopes</th><th>Status</th><th>Last used</th><th /></tr></thead>
        <tbody>
          {keys.data!.map((k) => (
            <tr key={k.id}>
              <td><div className="font-medium text-ink">{k.name}</div><div className="font-mono text-[11.5px] text-ink-3">{k.key_prefix}…</div></td>
              <td className="text-ink-2">#{k.owner_id}</td>
              <td><div className="flex max-w-[360px] flex-wrap gap-1">{k.scopes.map((s) => <Tag key={s}>{s}</Tag>)}</div></td>
              <td><Status value={k.revoked_at ? 'revoked' : 'active'} /></td>
              <td className="text-ink-2">{k.last_used_at ? date(k.last_used_at) : 'never'}</td>
              <td className="text-right">{!k.revoked_at && <Button size="sm" variant="danger" onClick={() => setTarget(k)}>Revoke</Button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <ConfirmDialog open={!!target} onClose={() => setTarget(null)} onConfirm={() => target && revoke.mutate(target.id)} loading={revoke.isPending} danger title={`Revoke ${target?.name}?`} confirmLabel="Revoke key">
        The key stops working immediately for its owner and any MCP or A2A client using it. The action is audited.
      </ConfirmDialog>
    </div>
  )
}

function AuditLog() {
  const [eventType, setEventType] = useState('')
  const [requestId, setRequestId] = useState('')
  const [applied, setApplied] = useState({ eventType: '', requestId: '' })
  const q = useQuery({
    queryKey: ['audit', applied],
    queryFn: () => api<Audit[]>(`/admin/audit-logs?limit=200${applied.eventType ? `&event_type=${encodeURIComponent(applied.eventType)}` : ''}${applied.requestId ? `&request_id=${encodeURIComponent(applied.requestId)}` : ''}`),
  })
  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); setApplied({ eventType: eventType.trim(), requestId: requestId.trim() }) }}>
        <div className="w-56"><Field label="Event type">{(p) => <Input {...p} value={eventType} onChange={(e) => setEventType(e.target.value)} placeholder="e.g. auth.login_failed" />}</Field></div>
        <div className="w-80"><Field label="Request ID">{(p) => <Input {...p} value={requestId} onChange={(e) => setRequestId(e.target.value)} placeholder="correlates logs, tools and runs" />}</Field></div>
        <Button type="submit">Filter</Button>
      </form>
      {q.isLoading ? <LoadingBlock /> : q.error ? <ErrorState error={q.error} /> : (
        <div className="max-h-[65vh] overflow-auto rounded-[var(--radius-md)] border border-rule bg-sheet">
          <table className="ledger w-full text-[12.5px]">
            <thead className="sticky top-0 bg-sheet"><tr><th>Time</th><th>Event</th><th>Actor</th><th>Request</th><th>Target</th><th className="!text-right">Status</th></tr></thead>
            <tbody>
              {q.data!.map((a) => (
                <tr key={a.id}>
                  <td className="whitespace-nowrap text-ink-2">{date(a.created_at)}</td>
                  <td className="font-mono text-[11.5px] text-ink">{a.event_type}</td>
                  <td className="text-ink-2">{a.actor_type}{a.actor_user_id ? ` #${a.actor_user_id}` : ''}{a.api_key_id ? ` · key ${a.api_key_id}` : ''}</td>
                  <td className="text-ink-2">{a.method} {a.path}<div className="font-mono text-[10.5px] text-ink-3">{a.request_id}</div></td>
                  <td className="text-ink-2">{a.target_type ? `${a.target_type} ${a.target_id ?? ''}` : '—'}</td>
                  <td className={`tnum text-right ${a.status_code && a.status_code >= 400 ? 'text-bad' : 'text-ink-2'}`}>{a.status_code ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function Maintenance() {
  const toast = useToast()
  const [result, setResult] = useState<unknown>(null)
  const recon = useMutation({ mutationFn: (fix: boolean) => api(`/admin/maintenance/reconcile?fix=${fix}`, { method: 'POST' }), onSuccess: setResult, onError: (e) => toast({ tone: 'error', title: 'Failed', body: errorMessage(e) }) })
  const purge = useMutation({ mutationFn: () => api('/admin/maintenance/purge', { method: 'POST' }), onSuccess: setResult, onError: (e) => toast({ tone: 'error', title: 'Failed', body: errorMessage(e) }) })
  const [confirmFix, setConfirmFix] = useState(false)
  return (
    <div className="space-y-6">
      <p className="max-w-2xl text-[13.5px] text-ink-2">The database is the source of truth; the vector index is derived from it. Reconcile compares the two and reports orphaned or missing vectors; applying the fix deletes orphans and re-queues documents with missing vectors. Retention purge applies the configured audit and payload retention windows.</p>
      <div className="flex flex-wrap gap-2">
        <Button loading={recon.isPending} onClick={() => recon.mutate(false)}>Check index consistency</Button>
        <Button variant="danger" onClick={() => setConfirmFix(true)}>Reconcile and fix</Button>
        <Button loading={purge.isPending} onClick={() => purge.mutate()}>Run retention purge</Button>
      </div>
      {result !== null && <pre className="max-h-80 overflow-auto rounded-[var(--radius-md)] border border-rule bg-sheet p-4 font-mono text-[12px] text-ink-2">{JSON.stringify(result, null, 2)}</pre>}
      <ConfirmDialog open={confirmFix} onClose={() => setConfirmFix(false)} onConfirm={() => { setConfirmFix(false); recon.mutate(true) }} danger title="Fix index inconsistencies?" confirmLabel="Fix now">
        Orphaned vectors are deleted and affected documents are re-indexed.
      </ConfirmDialog>
    </div>
  )
}
