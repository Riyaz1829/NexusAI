import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, GitBranch, Sparkles, Trash2, Wand2 } from 'lucide-react'
import { api, download, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useLimits } from '../lib/hooks'
import { bytes, date, int, num, pct } from '../lib/format'
import type { Dataset } from '../lib/types'
import { PageHeader, SectionTitle, Facts } from '../components/ui/Page'
import { Button } from '../components/ui/Button'
import { DropZone } from '../components/ui/DropZone'
import { ConfirmDialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Status, Tag } from '../components/ui/Feedback'
import { Field, Input, Select } from '../components/ui/Field'
import { Tabs } from '../components/ui/Tabs'
import { useToast } from '../components/ui/Toast'
import { ChartFrame } from '../components/charts/ChartFrame'
import { ColumnChart, RankBars } from '../components/charts/Bars'
import { CorrelationMatrix } from '../components/charts/Matrix'

interface ColumnProfile {
  name: string; dtype: string; kind: string; missing: number; missing_pct: number; unique: number; sample: unknown[]
  stats: Record<string, number | null> | null; top_values?: { value: string; count: number }[]
}
interface Profile {
  dataset_id: number
  columns: ColumnProfile[]
  stats: { rows: number; columns: number; missing_cells: number; missing_cells_pct: number; duplicate_rows: number; memory_bytes: number; kinds: Record<string, number> }
  correlations: { columns: string[]; matrix: (number | null)[][]; method: string } | null
  distributions: Record<string, { type: 'histogram'; bins: { start: number; end: number; count: number }[] } | { type: 'bar'; values: { value: string; count: number }[] }>
  insights: { type: string; severity: 'info' | 'warning' | 'critical'; column?: string; message: string }[]
  summary: string | null
  summary_meta: { provider: string; mode: string; grounded: boolean; unverified_numbers: string[] } | null
}
interface Version { id: number; version: number; rows: number; columns: number; created_at: string; parent_dataset_id: number | null; sha256: string; operation: { name: string; params: Record<string, unknown>; rows_before: number; rows_after: number } | null }

export default function DataPage() {
  const { id } = useParams()
  return id ? <Workspace id={Number(id)} /> : <Library />
}

function Library() {
  const { can } = useAuth()
  const limits = useLimits()
  const qc = useQueryClient()
  const toast = useToast()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const upload = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api<Dataset>('/datasets', { form }) },
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ['datasets'] })
      toast({ tone: 'success', title: 'Dataset uploaded', body: `${d.name}: ${int(d.row_count)} rows profiled` })
      nav(`/data/${d.id}`)
    },
    onError: (e) => toast({ tone: 'error', title: 'Upload failed', body: errorMessage(e) }),
  })
  const latest = useMemo(() => {
    const byRoot = new Map<number, Dataset>()
    for (const d of q.data ?? []) {
      const root = d.root_id ?? d.id
      const cur = byRoot.get(root)
      if (!cur || d.version > cur.version) byRoot.set(root, d)
    }
    return [...byRoot.values()].sort((a, b) => b.id - a.id)
  }, [q.data])
  return (
    <div className="space-y-10 animate-fade-up">
      <PageHeader eyebrow="Data Intelligence" title="Datasets"
        lede="Upload CSV or Excel files. Each upload is profiled — types, missing values, duplicates, outliers, distributions and correlations — and every cleaning step creates a new, traceable version." />
      {can('write') ? (
        <DropZone accept={['.csv', '.xlsx']} maxBytes={limits.max_upload_mb * 1024 * 1024} onFile={(f) => upload.mutate(f)} disabled={upload.isPending}
          label={upload.isPending ? 'Uploading and profiling…' : 'Drop a CSV or XLSX file, or choose one'}
          hint={`Up to ${limits.max_upload_mb} MB. Files are checked by content, not just extension.`} />
      ) : <Notice tone="info">You have read-only access to this workspace.</Notice>}
      <section aria-labelledby="ds-list">
        <SectionTitle id="ds-list" aside={`${latest.length} dataset${latest.length === 1 ? '' : 's'}`}>Library</SectionTitle>
        {q.isLoading ? <LoadingBlock /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : latest.length === 0 ? (
          <EmptyState title="No datasets yet">Upload a file above. Public samples (Bank Marketing, California Housing, Online Retail RFM) are in <code className="font-mono text-[12px]">samples/datasets</code>.</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="ledger w-full text-[13.5px]">
              <thead><tr><th>Name</th><th>Version</th><th className="!text-right">Rows</th><th className="!text-right">Columns</th><th>Type</th><th className="!text-right">Size</th><th>Created</th></tr></thead>
              <tbody>
                {latest.map((d) => (
                  <tr key={d.id} className="cursor-pointer" onClick={() => nav(`/data/${d.id}`)}>
                    <td><Link to={`/data/${d.id}`} className="link" onClick={(e) => e.stopPropagation()}>{d.name}</Link><div className="text-[12px] text-ink-3">{d.original_filename}</div></td>
                    <td><Tag>v{d.version}</Tag></td>
                    <td className="tnum text-right">{int(d.row_count)}</td>
                    <td className="tnum text-right">{d.column_count}</td>
                    <td className="uppercase text-ink-2">{d.file_type}</td>
                    <td className="tnum text-right text-ink-2">{bytes(d.size_bytes)}</td>
                    <td className="text-ink-2">{date(d.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

type Tab = 'overview' | 'columns' | 'correlations' | 'preview' | 'clean' | 'versions'

function Workspace({ id }: { id: number }) {
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const [tab, setTab] = useState<Tab>('overview')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const ds = useQuery({ queryKey: ['dataset', id], queryFn: () => api<Dataset>(`/datasets/${id}`) })
  const prof = useQuery({ queryKey: ['profile', id], queryFn: () => api<Profile>(`/datasets/${id}/profile`) })
  const versions = useQuery({ queryKey: ['versions', id], queryFn: () => api<Version[]>(`/datasets/${id}/versions`) })
  const del = useMutation({
    mutationFn: () => api(`/datasets/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['datasets'] }); toast({ tone: 'success', title: 'Dataset deleted' }); nav('/data') },
    onError: (e) => toast({ tone: 'error', title: 'Delete failed', body: errorMessage(e) }),
  })
  if (ds.isLoading) return <LoadingBlock rows={8} />
  if (ds.error) return <ErrorState error={ds.error} retry={() => ds.refetch()} />
  const d = ds.data!
  const p = prof.data
  return (
    <div className="space-y-8 animate-fade-up">
      <PageHeader eyebrow={<><Link to="/data" className="link">Datasets</Link> / v{d.version}</>} title={d.name}
        lede={<>{int(d.row_count)} rows × {d.column_count} columns · {d.original_filename} · {bytes(d.size_bytes)} · <span className="font-mono text-[12px]" title={d.content_sha256}>sha256 {d.content_sha256.slice(0, 12)}…</span></>}
        actions={<>
          <Button icon={<Download size={15} />} onClick={() => download(`/datasets/${id}/download`, `${d.name}_v${d.version}.csv`).catch((e) => toast({ tone: 'error', title: 'Download failed', body: errorMessage(e) }))}>Download CSV</Button>
          {can('write') && <Button variant="danger" icon={<Trash2 size={15} />} onClick={() => setConfirmDelete(true)}>Delete</Button>}
        </>} />
      <Tabs label="Dataset sections" value={tab} onChange={setTab} tabs={[
        { id: 'overview', label: 'Overview' }, { id: 'columns', label: 'Columns', count: d.column_count },
        { id: 'correlations', label: 'Correlations' }, { id: 'preview', label: 'Preview' },
        { id: 'clean', label: 'Clean' }, { id: 'versions', label: 'Versions', count: versions.data?.length },
      ]} />
      {prof.isLoading ? <LoadingBlock rows={8} /> : prof.error ? <ErrorState error={prof.error} retry={() => prof.refetch()} /> : p && (
        <div role="tabpanel">
          {tab === 'overview' && <OverviewTab d={d} p={p} />}
          {tab === 'columns' && <ColumnsTab p={p} />}
          {tab === 'correlations' && (p.correlations && p.correlations.columns.length > 1
            ? <ChartFrame title={`${p.correlations.method === 'pearson' ? 'Pearson' : p.correlations.method} correlation between numeric columns`} caption="Hover a cell for the exact coefficient" height={Math.min(520, 120 + p.correlations.columns.length * 44)}
                table={{ columns: ['', ...p.correlations.columns], rows: p.correlations.matrix.map((r, i) => [p.correlations!.columns[i], ...r.map((v) => (v === null ? '—' : v.toFixed(3)))]) }}>
                <CorrelationMatrix columns={p.correlations.columns} matrix={p.correlations.matrix} />
              </ChartFrame>
            : <EmptyState title="Not enough numeric columns">Correlation needs at least two numeric columns.</EmptyState>)}
          {tab === 'preview' && <PreviewTab id={id} total={d.row_count} />}
          {tab === 'clean' && <CleanTab d={d} p={p} />}
          {tab === 'versions' && <VersionsTab versions={versions.data ?? []} current={id} />}
        </div>
      )}
      <ConfirmDialog open={confirmDelete} onClose={() => setConfirmDelete(false)} onConfirm={() => del.mutate()} loading={del.isPending} danger
        title={`Delete ${d.name} v${d.version}?`} confirmLabel="Delete dataset">
        The file and its profile are removed. Models trained on this version keep their recorded lineage (dataset hash and version) but can no longer be retrained from it. This cannot be undone.
      </ConfirmDialog>
    </div>
  )
}

function OverviewTab({ d, p }: { d: Dataset; p: Profile }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const summary = useMutation({
    mutationFn: () => api<{ summary: string; meta: Profile['summary_meta'] }>(`/datasets/${d.id}/summary`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['profile', d.id] }),
    onError: (e) => toast({ tone: 'error', title: 'Summary failed', body: errorMessage(e) }),
  })
  const sev = { critical: 'bad', warning: 'warn', info: 'info' } as const
  const order = { critical: 0, warning: 1, info: 2 }
  return (
    <div className="grid gap-10 lg:grid-cols-[1.25fr_1fr]">
      <div className="space-y-8">
        <Facts cols={3} items={[
          ['Rows', int(p.stats.rows)], ['Columns', p.stats.columns], ['Duplicate rows', int(p.stats.duplicate_rows)],
          ['Missing cells', `${int(p.stats.missing_cells)} (${p.stats.missing_cells_pct}%)`],
          ['Column types', Object.entries(p.stats.kinds).map(([k, v]) => `${v} ${k}`).join(', ')], ['In memory', bytes(p.stats.memory_bytes)],
        ]} />
        <section aria-labelledby="ai-summary" className="border-t border-rule pt-6">
          <SectionTitle id="ai-summary" aside={p.summary_meta && <span>{p.summary_meta.mode === 'llm' ? p.summary_meta.provider : 'deterministic'} · {p.summary_meta.grounded ? 'numbers verified' : 'contains unverified numbers'}</span>}>Summary</SectionTitle>
          {p.summary ? (
            <>
              <p className="max-w-prose whitespace-pre-line text-[15px] leading-relaxed text-ink">{p.summary}</p>
              {p.summary_meta && !p.summary_meta.grounded && <div className="mt-3"><Notice tone="warn" title="Some numbers could not be verified">{p.summary_meta.unverified_numbers.join(', ')} do not appear in the computed profile.</Notice></div>}
            </>
          ) : <p className="text-sm text-ink-3">No summary yet. The summary is written from the computed profile only, then every number in it is checked against that profile.</p>}
          {can('write') && <Button className="mt-4" size="sm" icon={<Sparkles size={14} />} loading={summary.isPending} onClick={() => summary.mutate()}>{p.summary ? 'Regenerate summary' : 'Generate summary'}</Button>}
        </section>
      </div>
      <section aria-labelledby="insights">
        <SectionTitle id="insights" aside={`${p.insights.length} findings`}>Data-quality findings</SectionTitle>
        {p.insights.length === 0 ? <p className="text-sm text-ink-3">No issues detected.</p> : (
          <ul className="space-y-2">
            {[...p.insights].sort((a, b) => order[a.severity] - order[b.severity]).map((i, k) => (
              <li key={k}><Notice tone={sev[i.severity]}>{i.message}</Notice></li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function ColumnsTab({ p }: { p: Profile }) {
  const [sel, setSel] = useState(p.columns[0]?.name)
  const col = p.columns.find((c) => c.name === sel)
  const dist = sel ? p.distributions[sel] : undefined
  return (
    <div className="grid gap-8 lg:grid-cols-[1.3fr_1fr]">
      <div className="overflow-x-auto">
        <table className="ledger w-full text-[13px]">
          <thead><tr><th>Column</th><th>Type</th><th className="!text-right">Missing</th><th className="!text-right">Unique</th><th className="!text-right">Mean / top</th></tr></thead>
          <tbody>
            {p.columns.map((c) => (
              <tr key={c.name} aria-selected={c.name === sel} onClick={() => setSel(c.name)}
                className={`cursor-pointer ${c.name === sel ? '!bg-petrol-wash' : ''}`}>
                <td><button type="button" className="text-left font-medium text-ink hover:text-petrol" onClick={() => setSel(c.name)}>{c.name}</button></td>
                <td><Tag tone={c.kind === 'numeric' ? 'accent' : 'plain'}>{c.kind}</Tag> <span className="font-mono text-[11px] text-ink-3">{c.dtype}</span></td>
                <td className={`tnum text-right ${c.missing ? 'text-warn' : 'text-ink-3'}`}>{c.missing ? `${int(c.missing)} (${c.missing_pct}%)` : '0'}</td>
                <td className="tnum text-right">{int(c.unique)}</td>
                <td className="tnum text-right text-ink-2">{c.stats?.mean !== undefined ? num(c.stats.mean) : String(c.top_values?.[0]?.value ?? c.sample?.[0] ?? '—')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {col && (
        <div className="space-y-6 lg:sticky lg:top-20 lg:self-start">
          <div>
            <div className="eyebrow">Column</div>
            <h3 className="display mt-1 text-2xl text-ink">{col.name}</h3>
          </div>
          {col.stats && (
            <Facts cols={3} items={Object.entries(col.stats).filter(([k]) => ['mean', 'std', 'min', 'median', 'max', 'skew', 'outliers_iqr', 'zeros'].includes(k)).map(([k, v]) => [k.replace('_iqr', ' (IQR)'), num(v, 3)])} />
          )}
          {dist?.type === 'histogram' && (
            <ChartFrame title="Distribution" caption={`${dist.bins.length} equal-width bins`} height={220}
              table={{ columns: ['From', 'To', 'Count'], rows: dist.bins.map((b) => [num(b.start, 3), num(b.end, 3), b.count]) }}>
              <ColumnChart data={dist.bins.map((b) => ({ x: num(b.start, 2), count: b.count, tip: `${num(b.start, 3)} – ${num(b.end, 3)}` }))} x="x" y="count" unit="rows" />
            </ChartFrame>
          )}
          {dist?.type === 'bar' && (
            <ChartFrame title="Most frequent values" caption={`Top ${dist.values.length}`} height={Math.max(120, dist.values.length * 22)}
              table={{ columns: ['Value', 'Count'], rows: dist.values.map((v) => [v.value, v.count]) }}>
              <RankBars data={dist.values} label="value" value="count" format={(v) => int(v)} />
            </ChartFrame>
          )}
        </div>
      )}
    </div>
  )
}

function PreviewTab({ id, total }: { id: number; total: number }) {
  const [offset, setOffset] = useState(0)
  const limit = 50
  const q = useQuery({ queryKey: ['preview', id, offset], queryFn: () => api<{ columns: string[]; rows: unknown[][] }>(`/datasets/${id}/preview?offset=${offset}&limit=${limit}`), placeholderData: (prev) => prev })
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />
  if (!q.data) return <LoadingBlock rows={8} />
  return (
    <div className="space-y-3">
      <div className="max-h-[560px] overflow-auto rounded-[var(--radius-md)] border border-rule bg-sheet">
        <table className="ledger w-full text-[12.5px]">
          <thead className="sticky top-0 bg-sheet"><tr><th className="!text-right">#</th>{q.data.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {q.data.rows.map((r, i) => (
              <tr key={i}><td className="tnum text-right text-ink-3">{offset + i + 1}</td>{r.map((v, j) => <td key={j} className={`tnum whitespace-nowrap ${v === null ? 'text-ink-3 italic' : ''}`}>{v === null ? 'null' : String(v)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between text-[13px] text-ink-2">
        <span>Rows {int(offset + 1)}–{int(Math.min(offset + limit, total))} of {int(total)}</span>
        <div className="flex gap-2">
          <Button size="sm" disabled={offset === 0 || q.isFetching} onClick={() => setOffset(Math.max(0, offset - limit))}>Previous</Button>
          <Button size="sm" disabled={offset + limit >= total || q.isFetching} onClick={() => setOffset(offset + limit)}>Next</Button>
        </div>
      </div>
    </div>
  )
}

type Op = 'drop_duplicates' | 'impute' | 'drop_columns' | 'convert_type'

function CleanTab({ d, p }: { d: Dataset; p: Profile }) {
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const [op, setOp] = useState<Op>('drop_duplicates')
  const [cols, setCols] = useState<string[]>([])
  const [strategy, setStrategy] = useState('median')
  const [value, setValue] = useState('')
  const [to, setTo] = useState('float')
  const [error, setError] = useState<string | null>(null)
  const missingCols = p.columns.filter((c) => c.missing > 0)
  const run = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<{ dataset: Dataset; operation: { rows_before: number; rows_after: number } }>(`/datasets/${d.id}/clean`, { body }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['datasets'] })
      toast({ tone: 'success', title: `Created version ${r.dataset.version}`, body: `${int(r.operation.rows_before)} → ${int(r.operation.rows_after)} rows` })
      nav(`/data/${r.dataset.id}`)
    },
    onError: (e) => setError(errorMessage(e)),
  })
  if (!can('write')) return <Notice tone="info">Cleaning creates a new dataset version and needs Analyst access.</Notice>
  const submit = () => {
    setError(null)
    if (op === 'drop_duplicates') return run.mutate({ operation: op, keep: 'first', subset: cols.length ? cols : null })
    if (!cols.length) return setError('Choose at least one column')
    if (op === 'impute') {
      if (strategy === 'constant' && value === '') return setError('Enter the constant value')
      return run.mutate({ operation: op, columns: cols, strategy, value: strategy === 'constant' ? (isNaN(Number(value)) ? value : Number(value)) : null })
    }
    if (op === 'drop_columns') return run.mutate({ operation: op, columns: cols })
    return run.mutate({ operation: op, column: cols[0], to })
  }
  const pick = (op === 'impute' ? missingCols : p.columns)
  return (
    <div className="grid gap-10 lg:grid-cols-[1fr_1fr]">
      <div className="space-y-5">
        <p className="text-[13.5px] text-ink-2">The original is never modified. Each operation produces a new version with its parent, parameters and before/after row counts recorded.</p>
        <Field label="Operation">
          {(fp) => (
            <Select {...fp} value={op} onChange={(e) => { setOp(e.target.value as Op); setCols([]); setError(null) }}>
              <option value="drop_duplicates">Remove duplicate rows ({int(p.stats.duplicate_rows)} found)</option>
              <option value="impute">Fill or drop missing values</option>
              <option value="drop_columns">Drop columns</option>
              <option value="convert_type">Convert a column type</option>
            </Select>
          )}
        </Field>
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium text-ink-2">{op === 'drop_duplicates' ? 'Compare on columns (optional — all columns if none)' : op === 'convert_type' ? 'Column' : 'Columns'}</legend>
          {op === 'impute' && missingCols.length === 0 ? <p className="text-sm text-ink-3">No column has missing values.</p> : (
            <div className="flex max-h-48 flex-wrap gap-1.5 overflow-auto">
              {pick.map((c) => {
                const on = cols.includes(c.name)
                return (
                  <button key={c.name} type="button" aria-pressed={on}
                    onClick={() => setCols(op === 'convert_type' ? [c.name] : on ? cols.filter((x) => x !== c.name) : [...cols, c.name])}
                    className={`rounded-[4px] border px-2 py-1 text-[12.5px] transition-colors duration-150 ${on ? 'border-petrol bg-petrol-wash text-petrol' : 'border-rule-strong bg-sheet text-ink-2 hover:border-ink-3'}`}>
                    {c.name}{op === 'impute' && <span className="ml-1 text-ink-3">{c.missing}</span>}
                  </button>
                )
              })}
            </div>
          )}
        </fieldset>
        {op === 'impute' && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Strategy">
              {(fp) => <Select {...fp} value={strategy} onChange={(e) => setStrategy(e.target.value)}>
                <option value="median">Median (numeric)</option><option value="mean">Mean (numeric)</option><option value="mode">Most frequent</option>
                <option value="constant">Constant value</option><option value="drop_rows">Drop rows with missing values</option>
              </Select>}
            </Field>
            {strategy === 'constant' && <Field label="Value">{(fp) => <Input {...fp} value={value} onChange={(e) => setValue(e.target.value)} />}</Field>}
          </div>
        )}
        {op === 'convert_type' && (
          <Field label="Convert to">
            {(fp) => <Select {...fp} value={to} onChange={(e) => setTo(e.target.value)}>
              {['integer', 'float', 'string', 'datetime', 'category', 'boolean'].map((t) => <option key={t}>{t}</option>)}
            </Select>}
          </Field>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        <Button variant="primary" icon={<Wand2 size={15} />} loading={run.isPending} onClick={submit}>Apply and create v{d.version + 1}</Button>
      </div>
      <div>
        <SectionTitle>Columns with missing values</SectionTitle>
        {missingCols.length === 0 ? <p className="text-sm text-ink-3">None.</p> : (
          <RankBars data={missingCols.map((c) => ({ name: c.name, pct: c.missing_pct / 100 }))} label="name" value="pct" format={(v) => pct(v)} color="#f47230" />
        )}
      </div>
    </div>
  )
}

function VersionsTab({ versions, current }: { versions: Version[]; current: number }) {
  if (!versions.length) return <LoadingBlock />
  return (
    <ol className="relative ml-2 border-l border-rule-strong">
      {[...versions].reverse().map((v) => (
        <li key={v.id} className="relative pb-6 pl-6">
          <span className={`absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-paper ${v.id === current ? 'bg-petrol' : 'bg-rule-strong'}`} aria-hidden />
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <Link to={`/data/${v.id}`} className={`display text-lg ${v.id === current ? 'text-petrol' : 'text-ink hover:text-petrol'}`}>Version {v.version}</Link>
            {v.id === current && <Status value="active" label="Viewing" />}
            <span className="text-[12px] text-ink-3">{date(v.created_at)}</span>
          </div>
          <div className="mt-1 text-[13px] text-ink-2">
            {v.operation ? (
              <span className="inline-flex flex-wrap items-center gap-2"><GitBranch size={13} className="text-ink-3" aria-hidden />
                <Tag>{v.operation.name}</Tag>{int(v.operation.rows_before)} → {int(v.operation.rows_after)} rows
                {Object.entries(v.operation.params).filter(([k]) => !['operation', 'effect'].includes(k) && v.operation!.params[k] !== null).map(([k, val]) => <span key={k} className="font-mono text-[11px] text-ink-3">{k}={JSON.stringify(val)}</span>)}
              </span>
            ) : 'Original upload'}
            <span className="ml-2 font-mono text-[11px] text-ink-3">{int(v.rows)} × {v.columns} · {v.sha256.slice(0, 10)}</span>
          </div>
        </li>
      ))}
    </ol>
  )
}
