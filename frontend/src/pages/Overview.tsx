import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Bot, Database, FileText, FlaskConical } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ago, num, titleCase } from '../lib/format'
import { ChartFrame } from '../components/charts/ChartFrame'
import { ColumnChart } from '../components/charts/Bars'
import { EmptyState, ErrorState, LoadingBlock, Status } from '../components/ui/Feedback'
import { SectionTitle } from '../components/ui/Page'

interface OverviewData {
  counts: Record<'datasets' | 'documents' | 'models' | 'agent_runs' | 'reports' | 'pending_approvals', number>
  series: { days: string[]; datasets: number[]; documents: number[]; models: number[]; agent_runs: number[] }
  tool_usage: { tool: string; count: number }[]
  recent_runs: { id: number; request: string; status: string; started_at: string; steps: number }[]
  recent_reports: { id: number; title: string; kind: string; created_at: string }[]
  models: { id: number; name: string; version: number; task: string; algorithm: string; metric: string | null; value: number | null }[]
  activity: { type: string; id: number; title: string; detail: string; at: string }[]
}
interface SystemStatus {
  database: { dialect: string }
  llm: { provider: string; model?: string; reachable?: boolean | null; model_present?: boolean; [k: string]: unknown }
  embeddings: { provider: string; model: string }
  vector_store: { ok: boolean; vectors?: number; collection: string }
  rag_threshold: { value: number; calibrated: boolean }
  environment: string
  insecure_default_secrets: boolean
}

const ICON: Record<string, typeof Database> = { dataset: Database, document: FileText, model: FlaskConical, run: Bot }
const LINK: Record<string, (id: number) => string> = {
  dataset: (id) => `/data/${id}`, document: () => '/documents', model: (id) => `/ml?model=${id}`,
}

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export default function Overview() {
  const { user } = useAuth()
  const q = useQuery({ queryKey: ['overview'], queryFn: () => api<OverviewData>('/overview'), refetchInterval: 30000 })
  const sys = useQuery({ queryKey: ['system-status'], queryFn: () => api<SystemStatus>('/system/status') })
  if (q.isLoading) return <LoadingBlock rows={10} />
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />
  const d = q.data!
  const empty = d.counts.datasets + d.counts.documents + d.counts.models === 0
  const ledger: [string, number, string][] = [
    ['Datasets', d.counts.datasets, '/data'],
    ['Documents', d.counts.documents, '/documents'],
    ['Models', d.counts.models, '/ml'],
    ['Agent runs', d.counts.agent_runs, '/agents'],
    ['Reports', d.counts.reports, '/reports'],
  ]
  const series = (['datasets', 'documents', 'models', 'agent_runs'] as const).map((k) => ({
    key: k,
    rows: d.series.days.map((day, i) => ({ day: day.slice(5), value: d.series[k][i], tip: day })),
  }))
  return (
    <div className="space-y-12 animate-fade-up">
      <header className="flex flex-col gap-6 border-b border-rule pb-8 md:flex-row md:items-end md:justify-between">
        <div>
          <div className="eyebrow mb-2">{new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</div>
          <h1 className="display text-[40px] leading-[1.08] text-ink">{greeting()}{user?.full_name ? `, ${user.full_name.split(' ')[0]}` : ''}.</h1>
          <p className="mt-3 max-w-xl text-[15px] text-ink-2">
            {d.counts.pending_approvals > 0
              ? <>You have <Link to="/agents" className="link">{d.counts.pending_approvals} agent action{d.counts.pending_approvals > 1 ? 's' : ''} waiting for approval</Link>.</>
              : 'Everything in your workspace is up to date. Nothing is waiting for your approval.'}
          </p>
        </div>
        <dl className="grid grid-cols-3 gap-x-8 gap-y-4 sm:grid-cols-5">
          {ledger.map(([label, value, to]) => (
            <Link key={label} to={to} className="group block border-l border-rule pl-3 transition-colors hover:border-petrol">
              <dt className="eyebrow whitespace-nowrap group-hover:text-petrol">{label}</dt>
              <dd className="display tnum mt-1 text-[30px] leading-none text-ink">{value}</dd>
            </Link>
          ))}
        </dl>
      </header>

      {empty && (
        <EmptyState title="Start with your own data" action={
          <div className="flex flex-wrap gap-3 text-sm">
            <Link to="/data" className="link">Upload a CSV or Excel file</Link>
            <Link to="/documents" className="link">Add policy or report documents</Link>
          </div>}>
          Upload a dataset to profile it, or documents to ask grounded questions. Sample public datasets and
          synthetic documents ship in <code className="font-mono text-[12px]">samples/</code>.
        </EmptyState>
      )}

      <section aria-labelledby="activity-14d">
        <SectionTitle id="activity-14d" aside="Items created per day, last 14 days">Workspace activity</SectionTitle>
        <div className="grid gap-x-8 gap-y-8 border-t border-rule pt-5 sm:grid-cols-2 lg:grid-cols-4">
          {series.map((s) => (
            <ChartFrame key={s.key} title={titleCase(s.key)} caption={`${s.rows.reduce((a, r) => a + r.value, 0)} in 14 days`} height={120}
              table={{ columns: ['Day', titleCase(s.key)], rows: s.rows.map((r) => [r.tip, r.value]) }}>
              <ColumnChart data={s.rows} x="day" y="value" />
            </ChartFrame>
          ))}
        </div>
      </section>

      <div className="grid gap-12 lg:grid-cols-[1.4fr_1fr]">
        <section aria-labelledby="recent">
          <SectionTitle id="recent">Recent activity</SectionTitle>
          {d.activity.length === 0 ? <p className="border-t border-rule py-6 text-sm text-ink-3">No activity yet.</p> : (
            <ol className="border-t border-rule">
              {d.activity.map((a) => {
                const Icon = ICON[a.type] ?? Database
                const to = LINK[a.type]?.(a.id)
                const body = (
                  <>
                    <Icon size={15} className="mt-0.5 shrink-0 text-ink-3" aria-hidden />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13.5px] text-ink">{a.title}</span>
                      <span className="text-[12px] text-ink-3">{titleCase(a.type)} · {a.detail}</span>
                    </span>
                    <span className="shrink-0 text-[12px] text-ink-3">{ago(a.at)}</span>
                  </>
                )
                return (
                  <li key={`${a.type}-${a.id}`} className="border-b border-rule">
                    {to ? <Link to={to} className="flex gap-3 px-1 py-2.5 transition-colors hover:bg-wash">{body}</Link> : <div className="flex gap-3 px-1 py-2.5">{body}</div>}
                  </li>
                )
              })}
            </ol>
          )}
        </section>

        <div className="space-y-10">
          <section aria-labelledby="runs">
            <SectionTitle id="runs" aside={<Link to="/agents" className="link">All runs</Link>}>Agent runs</SectionTitle>
            {d.recent_runs.length === 0 ? <p className="border-t border-rule py-4 text-sm text-ink-3">No runs yet. <Link to="/agents" className="link">Ask the agents</Link>.</p> : (
              <ul className="border-t border-rule">
                {d.recent_runs.map((r) => (
                  <li key={r.id} className="border-b border-rule">
                    <Link to={`/agents?run=${r.id}`} className="block px-1 py-2.5 transition-colors hover:bg-wash">
                      <div className="flex items-center justify-between gap-3">
                        <Status value={r.status} />
                        <span className="text-[12px] text-ink-3">{ago(r.started_at)}</span>
                      </div>
                      <div className="mt-0.5 line-clamp-1 text-[13px] text-ink-2">{r.request}</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section aria-labelledby="models">
            <SectionTitle id="models" aside={<Link to="/ml" className="link">ML Studio</Link>}>Latest models</SectionTitle>
            {d.models.length === 0 ? <p className="border-t border-rule py-4 text-sm text-ink-3">No trained models yet.</p> : (
              <table className="ledger w-full text-[13px]">
                <thead><tr><th>Model</th><th>Task</th><th className="!text-right">Metric</th></tr></thead>
                <tbody>
                  {d.models.slice(0, 5).map((m) => (
                    <tr key={m.id}>
                      <td><Link to={`/ml?model=${m.id}`} className="link">{m.name}</Link> <span className="font-mono text-[11px] text-ink-3">v{m.version}</span></td>
                      <td className="text-ink-2">{m.task}</td>
                      <td className="tnum text-right">{m.metric} {num(m.value, 3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </div>
      </div>

      <section aria-labelledby="system" className="border-t border-rule pt-6">
        <SectionTitle id="system">System</SectionTitle>
        {sys.data ? (
          <dl className="grid gap-x-8 gap-y-3 text-[13px] sm:grid-cols-2 lg:grid-cols-4">
            <div><dt className="eyebrow">Language model</dt><dd className="mt-1 text-ink">{sys.data.llm.provider === 'rules' ? <>Rules <span className="text-ink-3">(deterministic, no LLM)</span></> : <>{sys.data.llm.provider}:{sys.data.llm.model} <Status value={sys.data.llm.reachable ? 'ready' : 'failed'} label={sys.data.llm.reachable ? 'reachable' : 'unreachable'} /></>}</dd></div>
            <div><dt className="eyebrow">Embeddings</dt><dd className="mt-1 truncate text-ink">{sys.data.embeddings.model}</dd></div>
            <div><dt className="eyebrow">Vector store</dt><dd className="mt-1 text-ink">{sys.data.vector_store.ok ? `${num(sys.data.vector_store.vectors ?? 0, 0)} vectors` : 'unavailable'}</dd></div>
            <div><dt className="eyebrow">Retrieval threshold</dt><dd className="mt-1 text-ink">distance ≤ {sys.data.rag_threshold.value} {sys.data.rag_threshold.calibrated ? '(calibrated)' : '(default, not calibrated)'}</dd></div>
          </dl>
        ) : sys.error ? <ErrorState error={sys.error} /> : <LoadingBlock rows={2} />}
        {sys.data?.insecure_default_secrets && <p className="mt-4 text-[13px] text-warn">Default secrets are in use. Set NEXUS_SECRET_KEY and NEXUS_API_KEY_PEPPER before deploying.</p>}
        <p className="mt-6 flex items-center gap-1 text-[12px] text-ink-3">Interactive API reference <a href="/api/docs" className="link inline-flex items-center gap-0.5">/api/docs<ArrowUpRight size={12} /></a></p>
      </section>
    </div>
  )
}
