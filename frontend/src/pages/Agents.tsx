import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, Bot, Check, ChevronRight, FileDown, ShieldAlert, Wrench, X } from 'lucide-react'
import { api, download, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ago, date, duration } from '../lib/format'
import type { Dataset, DocumentRow, Model } from '../lib/types'
import { PageHeader, SectionTitle } from '../components/ui/Page'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Status, Tag } from '../components/ui/Feedback'
import { Field, Select, Textarea } from '../components/ui/Field'
import { useToast } from '../components/ui/Toast'

interface Agent { name: string; label: string; role: string; description: string; tools: { name: string; consequential: boolean; scope: string }[] }
interface RunSummary { id: number; request: string; status: string; source: string; step_count: number; started_at: string; finished_at: string | null; planner: string | null; error: string | null }
interface Step { id: number; position: number; agent: string; status: string; input: Record<string, unknown>; output: { title?: string; summary?: string; warnings?: string[]; sources?: Record<string, unknown>[]; narrated_by?: string; facts?: Record<string, unknown> } | null; error: string | null; duration_ms: number | null; started_at: string | null }
interface ToolCall { id: number; step_id: number | null; tool: string; source: string; success: boolean; error: string | null; duration_ms: number | null; arguments: unknown; result: unknown; created_at: string }
interface Approval { id: number; action: string; details: Record<string, unknown>; status: string; step_position: number; decided_at: string | null }
interface RunDetail extends RunSummary {
  plan: { steps: { agent: string; goal: string; params: Record<string, unknown> }[]; planner?: string; notes?: string[]; step_state?: string[] }
  final_output: { answer: string; synthesized_by: string; failed_steps: number[]; warnings: string[]; report: { report_id: number } | null } | null
  context: Record<string, unknown>; steps: Step[]; tool_calls: ToolCall[]; approvals: Approval[]
}
interface PendingApproval { id: number; run_id: number; request: string; action: string; details: Record<string, unknown>; status: string; created_at: string }

const ACTIVE = new Set(['planning', 'running', 'cancel_requested'])
const SOURCE: Record<string, string> = { ui: 'Web UI', a2a: 'A2A client', mcp: 'MCP client', api: 'REST API' }

export default function AgentsPage() {
  const [params, setParams] = useSearchParams()
  const runId = params.get('run') ? Number(params.get('run')) : null
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api<RunSummary[]>('/agents/runs?limit=50'), refetchInterval: (q) => ((q.state.data ?? []).some((r) => ACTIVE.has(r.status)) ? 2000 : 15000) })
  const pending = useQuery({ queryKey: ['approvals'], queryFn: () => api<PendingApproval[]>('/approvals'), refetchInterval: 5000 })
  const open = (id: number | null) => setParams(id ? { run: String(id) } : {})
  return (
    <div className="space-y-10 animate-fade-up">
      <PageHeader eyebrow="AI Agents" title="Agent workspace"
        lede="Describe what you need. The supervisor plans steps for specialist agents — data analyst, document researcher, ML predictor and report writer — who act only through typed, permission-checked tools. Training and dataset changes pause for your approval." />
      {(pending.data ?? []).length > 0 && <Approvals items={pending.data!} onOpen={open} />}
      <div className="grid gap-10 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-10">
          <Composer onCreated={open} />
          {runId ? <RunView id={runId} /> : null}
        </div>
        <aside className="space-y-10">
          <section aria-labelledby="history">
            <SectionTitle id="history" aside={runs.data ? `${runs.data.length}` : undefined}>Run history</SectionTitle>
            {runs.isLoading ? <LoadingBlock /> : runs.error ? <ErrorState error={runs.error} /> : runs.data!.length === 0 ? <p className="border-t border-rule py-4 text-sm text-ink-3">No runs yet.</p> : (
              <ul className="border-t border-rule">
                {runs.data!.map((r) => (
                  <li key={r.id} className="border-b border-rule">
                    <button type="button" onClick={() => open(r.id)} aria-current={r.id === runId}
                      className={`block w-full px-2 py-2.5 text-left transition-colors hover:bg-wash ${r.id === runId ? 'bg-petrol-wash' : ''}`}>
                      <div className="flex items-center justify-between gap-2"><Status value={r.status} /><span className="text-[11.5px] text-ink-3">#{r.id} · {ago(r.started_at)}</span></div>
                      <div className="mt-0.5 line-clamp-2 text-[13px] text-ink-2">{r.request}</div>
                      {r.source !== 'ui' && <div className="mt-1"><Tag tone="accent">{SOURCE[r.source] ?? r.source}</Tag></div>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <Roster />
        </aside>
      </div>
    </div>
  )
}

function Approvals({ items, onOpen }: { items: PendingApproval[]; onOpen: (id: number) => void }) {
  return (
    <section aria-labelledby="pending" className="rounded-[var(--radius-lg)] border border-[color-mix(in_srgb,var(--color-warn)_35%,transparent)] bg-warn-wash px-5 py-4">
      <h2 id="pending" className="flex items-center gap-2 text-[14px] font-medium text-warn"><ShieldAlert size={16} aria-hidden />{items.length} action{items.length > 1 ? 's' : ''} waiting for your approval</h2>
      <ul className="mt-2 space-y-1">
        {items.map((a) => (
          <li key={a.id}><button type="button" className="link text-left text-[13.5px]" onClick={() => onOpen(a.run_id)}>Run #{a.run_id}: {a.action.replace(/_/g, ' ')} — {a.request.slice(0, 90)}</button></li>
        ))}
      </ul>
    </section>
  )
}

function Composer({ onCreated }: { onCreated: (id: number) => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [request, setRequest] = useState('')
  const [datasetId, setDatasetId] = useState('')
  const [modelId, setModelId] = useState('')
  const [docIds, setDocIds] = useState<number[]>([])
  const [task, setTask] = useState('')
  const [target, setTarget] = useState('')
  const [error, setError] = useState<string | null>(null)
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const models = useQuery({ queryKey: ['models'], queryFn: () => api<Model[]>('/ml/models') })
  const docs = useQuery({ queryKey: ['documents'], queryFn: () => api<DocumentRow[]>('/documents') })
  const create = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<RunSummary>('/agents/runs', { body }),
    onSuccess: (r) => { setRequest(''); qc.invalidateQueries({ queryKey: ['runs'] }); onCreated(r.id) },
    onError: (e) => setError(errorMessage(e)),
  })
  if (!can('write')) return <Notice tone="info">Viewers can follow runs; starting one needs Analyst access.</Notice>
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (request.trim().length < 3) return setError('Describe the task in a few words')
    setError(null)
    const context: Record<string, unknown> = {}
    if (datasetId) context.dataset_id = Number(datasetId)
    if (modelId) context.model_id = Number(modelId)
    if (docIds.length) context.document_ids = docIds
    if (task) context.task = task
    if (target.trim()) context.target = target.trim()
    create.mutate({ request: request.trim(), context })
  }
  const examples = [
    'Analyse my latest dataset and summarise the main data-quality issues',
    'What does the returns policy say about refunds, and produce a report',
    'Explain my best model and what drives its predictions',
  ]
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="What should the agents do?" error={error}>
        {(p) => <Textarea {...p} rows={3} maxLength={2000} value={request} onChange={(e) => setRequest(e.target.value)} placeholder="e.g. Analyse dataset 1, check the travel policy for the London hotel limit, and write a report" />}
      </Field>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px]">
        {examples.map((x) => <button key={x} type="button" className="link text-left" onClick={() => setRequest(x)}>{x}</button>)}
      </div>
      <details className="group rounded-[var(--radius-md)] border border-rule bg-sheet">
        <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-2.5 text-[13px] text-ink-2">
          <ChevronRight size={14} className="transition-transform duration-200 group-open:rotate-90" aria-hidden />Context (optional) — pin the resources the agents should use
        </summary>
        <div className="grid gap-4 border-t border-rule px-4 py-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Dataset">{(p) => <Select {...p} value={datasetId} onChange={(e) => setDatasetId(e.target.value)}><option value="">Agent decides</option>{(datasets.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name} v{d.version}</option>)}</Select>}</Field>
          <Field label="Model">{(p) => <Select {...p} value={modelId} onChange={(e) => setModelId(e.target.value)}><option value="">Agent decides</option>{(models.data ?? []).filter((m) => m.status === 'ready').map((m) => <option key={m.id} value={m.id}>{m.name} v{m.version}</option>)}</Select>}</Field>
          <Field label="Training task" hint="Only for training requests">{(p) => <Select {...p} value={task} onChange={(e) => setTask(e.target.value)}><option value="">—</option><option>classification</option><option>regression</option><option>clustering</option></Select>}</Field>
          <Field label="Training target">{(p) => <input {...p} value={target} onChange={(e) => setTarget(e.target.value)} className="h-9 w-full rounded-[var(--radius-md)] border border-rule-strong bg-sheet px-3 text-sm" />}</Field>
          <fieldset className="sm:col-span-2 lg:col-span-4">
            <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Documents</legend>
            <div className="flex flex-wrap gap-1.5">
              {(docs.data ?? []).filter((d) => d.status === 'indexed').map((d) => {
                const on = docIds.includes(d.id)
                return <button key={d.id} type="button" aria-pressed={on} onClick={() => setDocIds(on ? docIds.filter((x) => x !== d.id) : [...docIds, d.id])}
                  className={`rounded-[4px] border px-2 py-1 text-[12px] transition-colors ${on ? 'border-petrol bg-petrol-wash text-petrol' : 'border-rule bg-sheet text-ink-2 hover:border-ink-3'}`}>{d.filename}</button>
              })}
            </div>
          </fieldset>
        </div>
      </details>
      <Button type="submit" variant="primary" icon={<Bot size={15} />} loading={create.isPending}>Start run</Button>
    </form>
  )
}

function RunView({ id }: { id: number }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [decision, setDecision] = useState<{ approval: Approval; approve: boolean } | null>(null)
  const [cancelOpen, setCancelOpen] = useState(false)
  const q = useQuery({ queryKey: ['run', id], queryFn: () => api<RunDetail>(`/agents/runs/${id}`), refetchInterval: (s) => (s.state.data && (ACTIVE.has(s.state.data.status) || s.state.data.status === 'awaiting_approval') ? 1500 : false) })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['run', id] }); qc.invalidateQueries({ queryKey: ['runs'] }); qc.invalidateQueries({ queryKey: ['approvals'] }); qc.invalidateQueries({ queryKey: ['notifications'] }) }
  const decide = useMutation({
    mutationFn: ({ approval, approve }: { approval: Approval; approve: boolean }) => api(`/approvals/${approval.id}/${approve ? 'approve' : 'reject'}`, { method: 'POST' }),
    onSuccess: (_, v) => { setDecision(null); refresh(); toast({ tone: 'success', title: v.approve ? 'Approved — the run continues' : 'Rejected — the step is skipped' }) },
    onError: (e) => toast({ tone: 'error', title: 'Decision failed', body: errorMessage(e) }),
  })
  const cancel = useMutation({
    mutationFn: () => api(`/agents/runs/${id}/cancel`, { method: 'POST' }),
    onSuccess: () => { setCancelOpen(false); refresh(); toast({ tone: 'info', title: 'Cancellation requested', body: 'The current step finishes, then the run stops.' }) },
    onError: (e) => toast({ tone: 'error', title: 'Cancel failed', body: errorMessage(e) }),
  })
  if (q.isLoading) return <LoadingBlock rows={8} />
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />
  const r = q.data!
  const planned = r.plan?.steps ?? []
  const stepByPos = new Map(r.steps.map((s) => [s.position, s]))
  const pendingApprovals = r.approvals.filter((a) => a.status === 'pending')
  const cancellable = ACTIVE.has(r.status) || r.status === 'awaiting_approval'
  return (
    <section aria-labelledby="run-title" className="space-y-6 border-t-2 border-ink pt-6">
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0">
          <div className="eyebrow">Run #{r.id} · {SOURCE[r.source] ?? r.source} · planned by {r.planner ?? '—'} · {date(r.started_at)}</div>
          <h2 id="run-title" className="display mt-1 text-[26px] leading-snug text-ink">{r.request}</h2>
          <div className="mt-2"><Status value={r.status} /></div>
        </div>
        {can('write') && cancellable && <Button variant="danger" size="sm" icon={<Ban size={14} />} onClick={() => setCancelOpen(true)}>Cancel run</Button>}
      </div>
      {(r.plan?.notes ?? []).length > 0 && <ul className="space-y-1 text-[12.5px] text-ink-3">{r.plan.notes!.map((n, i) => <li key={i}>Planner note: {n}</li>)}</ul>}

      {pendingApprovals.map((a) => (
        <div key={a.id} className="rounded-[var(--radius-lg)] border border-[color-mix(in_srgb,var(--color-warn)_40%,transparent)] bg-warn-wash p-4">
          <div className="flex items-center gap-2 text-[14px] font-medium text-warn"><ShieldAlert size={16} aria-hidden />Approval needed: {a.action.replace(/_/g, ' ')}</div>
          <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-sheet/70 p-2 font-mono text-[11.5px] text-ink-2">{JSON.stringify(a.details, null, 2)}</pre>
          {can('write') && <div className="mt-3 flex gap-2">
            <Button variant="primary" size="sm" icon={<Check size={14} />} onClick={() => setDecision({ approval: a, approve: true })}>Approve</Button>
            <Button size="sm" icon={<X size={14} />} onClick={() => setDecision({ approval: a, approve: false })}>Reject</Button>
          </div>}
        </div>
      ))}

      <ol className="relative space-y-0" aria-label="Run timeline">
        {planned.map((p, pos) => {
          const s = stepByPos.get(pos)
          const state = s?.status ?? r.plan.step_state?.[pos] ?? 'pending'
          const calls = s ? r.tool_calls.filter((t) => t.step_id === s.id) : []
          return (
            <li key={pos} className="relative grid grid-cols-[28px_1fr] gap-3 pb-6">
              <span aria-hidden className={`relative z-10 mt-0.5 flex h-7 w-7 items-center justify-center rounded-full border font-mono text-[11px] ${state === 'completed' ? 'border-good bg-good-wash text-good' : state === 'failed' || state === 'timed_out' ? 'border-bad bg-bad-wash text-bad' : state === 'running' ? 'border-petrol bg-petrol-wash text-petrol' : 'border-rule-strong bg-sheet text-ink-3'}`}>{pos + 1}</span>
              {pos < planned.length - 1 && <span aria-hidden className="absolute left-[13.5px] top-8 h-[calc(100%-28px)] w-px bg-rule-strong" />}
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="text-[14px] font-medium text-ink">{p.agent.replace(/_/g, ' ')}</span>
                  <Status value={state === 'pending' ? 'queued' : state} />
                  {s?.duration_ms != null && <span className="text-[12px] text-ink-3">{duration(s.duration_ms)}</span>}
                  {s?.output?.narrated_by && <span className="text-[12px] text-ink-3">· narrated by {s.output.narrated_by}</span>}
                </div>
                <div className="text-[12.5px] text-ink-3">{p.goal}</div>
                {Object.keys(p.params ?? {}).length > 0 && <div className="mt-1 flex flex-wrap gap-1">{Object.entries(p.params).map(([k, v]) => <Tag key={k}>{k}={typeof v === 'string' ? v.slice(0, 60) : JSON.stringify(v)}</Tag>)}</div>}
                {s?.error && <div className="mt-2"><Notice tone="bad">{s.error}</Notice></div>}
                {s?.output?.summary && <p className="mt-2 max-w-prose whitespace-pre-line text-[14px] leading-relaxed text-ink">{s.output.summary}</p>}
                {(s?.output?.warnings ?? []).map((w, i) => <p key={i} className="mt-1 text-[12.5px] text-warn">{w}</p>)}
                {(s?.output?.sources ?? []).filter((x) => x.type === 'document').length > 0 && (
                  <div className="mt-2 text-[12.5px] text-ink-2">Sources: {(s!.output!.sources!).filter((x) => x.type === 'document').map((x, i) => <span key={i} className="mr-2">{String(x.filename)}{x.page ? `, p. ${x.page}` : ''}</span>)}</div>
                )}
                {calls.length > 0 && (
                  <details className="mt-2 text-[12.5px]">
                    <summary className="inline-flex cursor-pointer items-center gap-1.5 text-ink-3 hover:text-ink"><Wrench size={12} aria-hidden />{calls.length} tool call{calls.length > 1 ? 's' : ''}</summary>
                    <ul className="mt-2 space-y-1.5 border-l border-rule pl-3">
                      {calls.map((t) => (
                        <li key={t.id}>
                          <span className="font-mono text-ink">{t.tool}</span> <Status value={t.success ? 'completed' : 'failed'} label={t.success ? 'ok' : 'error'} /> <span className="text-ink-3">{duration(t.duration_ms)}</span>
                          {t.error && <div className="text-bad">{t.error}</div>}
                          <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap rounded bg-wash p-2 font-mono text-[11px] text-ink-2">{JSON.stringify(t.arguments)}</pre>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            </li>
          )
        })}
      </ol>

      {r.final_output && (
        <div className="rounded-[var(--radius-lg)] bg-sheet p-5 ring-1 ring-rule">
          <div className="eyebrow mb-2">Answer · synthesised by {r.final_output.synthesized_by === 'rules' ? 'rules (deterministic)' : r.final_output.synthesized_by}</div>
          <p className="max-w-prose whitespace-pre-line text-[15px] leading-relaxed text-ink">{r.final_output.answer}</p>
          {r.final_output.warnings.map((w, i) => <p key={i} className="mt-2 text-[12.5px] text-warn">{w}</p>)}
          {r.final_output.report && (
            <div className="mt-4 flex flex-wrap gap-2">
              <Link to="/reports" className="link inline-flex items-center gap-1 text-[13px]">Open in Reports</Link>
              <Button size="sm" icon={<FileDown size={14} />} onClick={() => download(`/reports/${r.final_output!.report!.report_id}/download?format=pdf`, `report-${r.final_output!.report!.report_id}.pdf`)}>PDF</Button>
              <Button size="sm" icon={<FileDown size={14} />} onClick={() => download(`/reports/${r.final_output!.report!.report_id}/download?format=md`, `report-${r.final_output!.report!.report_id}.md`)}>Markdown</Button>
            </div>
          )}
        </div>
      )}
      {r.error && <Notice tone="bad" title="Run failed">{r.error}</Notice>}

      <ConfirmDialog open={!!decision} onClose={() => setDecision(null)} onConfirm={() => decision && decide.mutate(decision)} loading={decide.isPending} danger={decision ? !decision.approve : false}
        title={decision?.approve ? `Approve ${decision.approval.action.replace(/_/g, ' ')}?` : 'Reject this action?'} confirmLabel={decision?.approve ? 'Approve and continue' : 'Reject'}>
        {decision?.approve ? 'The agent will run this action with the parameters shown, under your account. It is recorded in the audit log.' : 'The step is skipped and the run continues with the remaining steps.'}
      </ConfirmDialog>
      <ConfirmDialog open={cancelOpen} onClose={() => setCancelOpen(false)} onConfirm={() => cancel.mutate()} loading={cancel.isPending} danger title="Cancel this run?" confirmLabel="Cancel run">
        Pending approvals expire and no further steps start. Results already produced are kept.
      </ConfirmDialog>
    </section>
  )
}

function Roster() {
  const q = useQuery({ queryKey: ['agents'], queryFn: () => api<Agent[]>('/agents'), staleTime: Infinity })
  if (!q.data) return null
  return (
    <section aria-labelledby="roster">
      <SectionTitle id="roster">Agents and tools</SectionTitle>
      <ul className="space-y-4 border-t border-rule pt-4">
        {q.data.map((a) => (
          <li key={a.name}>
            <div className="text-[13.5px] font-medium text-ink">{a.label} <span className="font-normal text-ink-3">· {a.role}</span></div>
            <p className="text-[12.5px] text-ink-2">{a.description}</p>
            {a.tools.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{a.tools.map((t) => <Tag key={t.name} tone={t.consequential ? 'accent' : 'plain'}>{t.name}{t.consequential ? ' · approval' : ''}</Tag>)}</div>}
          </li>
        ))}
      </ul>
      {q.data.length === 0 && <EmptyState title="No agents" />}
    </section>
  )
}
