import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical, Play, Trash2 } from 'lucide-react'
import { api, errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'
import { algorithmName, date, int, num, pct, titleCase } from '../lib/format'
import type { Dataset, Model, ModelDetail } from '../lib/types'
import { PageHeader, SectionTitle, Facts } from '../components/ui/Page'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock, Notice, Status, Tag } from '../components/ui/Feedback'
import { Checkbox, Field, Input, Select } from '../components/ui/Field'
import { Tabs } from '../components/ui/Tabs'
import { useToast } from '../components/ui/Toast'
import { ChartFrame } from '../components/charts/ChartFrame'
import { ColumnChart, LineSeries, RankBars } from '../components/charts/Bars'
import { ConfusionMatrix } from '../components/charts/Matrix'
import { SERIES } from '../components/charts/scales'

type Task = 'classification' | 'regression' | 'clustering'
type Algorithms = Record<Task, Record<string, { label: string; framework: string; defaults: Record<string, unknown> }>>
interface Evaluation {
  available: boolean
  metrics: Record<string, number | string | null>
  confusion_matrix: { labels: string[]; matrix: number[][] } | null
  split_info: Record<string, unknown>
  details: {
    feature_importance?: { feature: string; importance: number }[]
    class_balance_test?: Record<string, number>
    k_search?: { k: number; silhouette: number; inertia: number; smallest_cluster_share?: number; eligible?: boolean }[]
    k_selection?: string
    log1p_columns?: string[]
    cluster_profiles?: { cluster: number; size: number; share_pct: number; numeric_means: Record<string, number>; top_categories: Record<string, string> }[]
    training_history?: { epoch: number; train_loss: number; val_loss: number }[]
    [k: string]: unknown
  }
}
interface ProfileCols { columns: { name: string; kind: string; unique: number }[] }

const BUSY = new Set(['queued', 'training'])
const METRIC_LABEL: Record<string, string> = { f1: 'F1', r2: 'R²', silhouette: 'Silhouette', accuracy: 'Accuracy', roc_auc: 'ROC AUC', rmse: 'RMSE', mae: 'MAE' }

export default function MLPage() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('model') ? Number(params.get('model')) : null
  const [tab, setTab] = useState<'registry' | 'train'>(selected ? 'registry' : 'registry')
  const models = useQuery({
    queryKey: ['models'], queryFn: () => api<Model[]>('/ml/models'),
    refetchInterval: (q) => ((q.state.data ?? []).some((m) => BUSY.has(m.status)) ? 2000 : false),
  })
  const select = (id: number | null) => setParams(id ? { model: String(id) } : {})
  return (
    <div className="space-y-8 animate-fade-up">
      <PageHeader eyebrow="ML Studio" title="Models"
        lede="Train classification, regression and clustering models on your datasets with scikit-learn pipelines or a PyTorch MLP. Every model is registered with its dataset version and hash, seed, hyperparameters, dependency versions and artifact checksum." />
      <Tabs label="ML sections" value={tab} onChange={setTab} tabs={[{ id: 'registry', label: 'Registry', count: models.data?.length }, { id: 'train', label: 'Train' }]} />
      {models.error ? <ErrorState error={models.error} retry={() => models.refetch()} /> : models.isLoading ? <LoadingBlock rows={8} /> : tab === 'train'
        ? <TrainForm onStarted={(id) => { setTab('registry'); select(id) }} />
        : <Registry models={models.data ?? []} selected={selected} onSelect={select} onTrain={() => setTab('train')} />}
    </div>
  )
}

function headline(m: Model): string {
  const k = m.metrics_summary?.headline_metric as unknown as string | undefined
  const v = m.metrics_summary?.value
  return k ? `${METRIC_LABEL[k] ?? k} ${num(v, 3)}` : '—'
}

function Registry({ models, selected, onSelect, onTrain }: { models: Model[]; selected: number | null; onSelect: (id: number | null) => void; onTrain: () => void }) {
  if (models.length === 0) return (
    <EmptyState title="No models yet" icon={<FlaskConical size={22} />} action={<Button variant="primary" onClick={onTrain}>Train a model</Button>}>
      Pick a dataset and a target column; NexusAI trains the algorithms you choose on the same split so they can be compared fairly.
    </EmptyState>
  )
  return (
    <div className="space-y-10">
      <div className="overflow-x-auto">
        <table className="ledger w-full text-[13.5px]">
          <thead><tr><th>Model</th><th>Algorithm</th><th>Task</th><th>Target</th><th>Dataset</th><th>Status</th><th className="!text-right">Headline</th><th>Trained</th></tr></thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.id} onClick={() => onSelect(m.id)} className={`cursor-pointer ${m.id === selected ? '!bg-petrol-wash' : ''}`} aria-selected={m.id === selected}>
                <td><button type="button" className="text-left font-medium text-ink hover:text-petrol" onClick={() => onSelect(m.id)}>{m.name}</button> <Tag>v{m.version}</Tag></td>
                <td className="text-ink-2">{algorithmName(m.algorithm)} <span className="font-mono text-[11px] text-ink-3">{m.framework}</span></td>
                <td className="text-ink-2">{m.task_type}</td>
                <td className="font-mono text-[12px] text-ink-2">{m.target_column ?? '—'}</td>
                <td className="text-ink-2">#{m.dataset_id} v{m.dataset_version}</td>
                <td><Status value={m.status} /></td>
                <td className="tnum text-right">{m.status === 'ready' ? headline(m) : '—'}</td>
                <td className="text-ink-2">{date(m.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {selected && <ModelView id={selected} siblings={models} onDeleted={() => onSelect(null)} />}
    </div>
  )
}

function ModelView({ id, siblings, onDeleted }: { id: number; siblings: Model[]; onDeleted: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [confirm, setConfirm] = useState(false)
  const m = useQuery({ queryKey: ['model', id], queryFn: () => api<ModelDetail>(`/ml/models/${id}`), refetchInterval: (q) => (q.state.data && BUSY.has(q.state.data.status) ? 2000 : false) })
  const ready = m.data?.status === 'ready'
  const ev = useQuery({ queryKey: ['evaluation', id], queryFn: () => api<Evaluation>(`/ml/models/${id}/evaluation`), enabled: ready })
  const del = useMutation({
    mutationFn: () => api(`/ml/models/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['models'] }); setConfirm(false); onDeleted(); toast({ tone: 'success', title: 'Model deleted' }) },
    onError: (e) => toast({ tone: 'error', title: 'Delete failed', body: errorMessage(e) }),
  })
  if (m.isLoading) return <LoadingBlock rows={6} />
  if (m.error) return <ErrorState error={m.error} />
  const d = m.data!
  const group = siblings.filter((s) => s.training_group && s.training_group === d.training_group && s.status === 'ready')
  const metricKey = d.metrics_summary?.headline_metric as unknown as string | undefined
  return (
    <section aria-labelledby="model-title" className="space-y-8 border-t-2 border-ink pt-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div>
          <div className="eyebrow">{d.task_type} · {algorithmName(d.algorithm)} · {d.framework}</div>
          <h2 id="model-title" className="display mt-1 text-[30px] text-ink">{d.name} <span className="text-ink-3">v{d.version}</span></h2>
          <div className="mt-1"><Status value={d.status} /></div>
        </div>
        {can('write') && <Button variant="danger" size="sm" icon={<Trash2 size={14} />} onClick={() => setConfirm(true)}>Delete model</Button>}
      </div>
      {d.status === 'failed' && <Notice tone="bad" title="Training failed">{d.error}</Notice>}
      {d.status === 'corrupted' && <Notice tone="bad" title="Artifact integrity check failed">{d.error ?? 'The saved artifact no longer matches its recorded checksum; it will not be loaded.'}</Notice>}
      {BUSY.has(d.status) && <Notice tone="info" title="Training in progress">This page refreshes automatically.</Notice>}
      {ready && ev.data && <Evaluation d={d} ev={ev.data} />}
      {ready && group.length > 1 && metricKey && (
        <div className="grid gap-8 lg:grid-cols-2">
          <ChartFrame title={`Comparison on the same split · ${METRIC_LABEL[metricKey] ?? metricKey}`} caption={`Training group ${d.training_group?.slice(0, 8)}; higher is better`} height={group.length * 26 + 10}
            table={{ columns: ['Model', 'Algorithm', METRIC_LABEL[metricKey] ?? metricKey], rows: group.map((g) => [`${g.name} v${g.version}`, algorithmName(g.algorithm), num(g.metrics_summary.value, 4)]) }}>
            <RankBars data={group.map((g) => ({ name: algorithmName(g.algorithm), value: g.metrics_summary.value ?? 0 }))} label="name" value="value" />
          </ChartFrame>
          <div className="overflow-x-auto">
            <table className="ledger w-full text-[12.5px]">
              <thead><tr><th>Algorithm</th>{Object.keys(group[0].metrics_summary).filter((k) => k !== 'headline_metric' && k !== 'value').map((k) => <th key={k} className="!text-right">{METRIC_LABEL[k] ?? k}</th>)}</tr></thead>
              <tbody>{group.map((g) => <tr key={g.id} className={g.id === d.id ? '!bg-petrol-wash' : ''}><td>{algorithmName(g.algorithm)}</td>{Object.entries(g.metrics_summary).filter(([k]) => k !== 'headline_metric' && k !== 'value').map(([k, v]) => <td key={k} className="tnum text-right">{num(v, 4)}</td>)}</tr>)}</tbody>
            </table>
          </div>
        </div>
      )}
      {ready && <Predict d={d} />}
      <Lineage d={d} />
      <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} onConfirm={() => del.mutate()} loading={del.isPending} danger title={`Delete ${d.name} v${d.version}?`} confirmLabel="Delete model">
        The artifact files and registry entry are removed. Past predictions stay in the audit trail. This cannot be undone.
      </ConfirmDialog>
    </section>
  )
}

function Evaluation({ d, ev }: { d: ModelDetail; ev: Evaluation }) {
  const mt = ev.metrics
  const items: [string, string][] = Object.entries(mt).filter(([, v]) => typeof v === 'number').map(([k, v]) => [METRIC_LABEL[k] ?? titleCase(k), ['accuracy', 'precision', 'recall', 'balanced_accuracy'].includes(k) ? pct(v as number) : num(v, 4)])
  const fi = (ev.details.feature_importance ?? []).slice(0, 12)
  return (
    <div className="space-y-8">
      <div>
        <SectionTitle aside={ev.split_info.test_rows ? `held-out test set: ${int(Number(ev.split_info.test_rows))} rows${ev.split_info.stratified ? ', stratified' : ''}, seed ${ev.split_info.seed}` : String(ev.split_info.note ?? '')}>Evaluation</SectionTitle>
        <Facts cols={5} items={items.slice(0, 10)} />
        {d.task_type === 'classification' && typeof mt.recall === 'number' && mt.recall < 0.5 && ev.details.class_balance_test && (
          <div className="mt-4"><Notice tone="warn" title="Imbalanced target">Test-set classes: {Object.entries(ev.details.class_balance_test).map(([k, v]) => `${k} ${int(v)}`).join(', ')}. Accuracy alone overstates quality here; compare F1, recall and balanced accuracy.</Notice></div>
        )}
      </div>
      <div className="grid gap-10 lg:grid-cols-2">
        {ev.confusion_matrix && (
          <ChartFrame title="Confusion matrix" caption="Rows are actual classes; shading is the share of each row" height={Math.max(140, ev.confusion_matrix.labels.length * 56 + 40)}
            table={{ columns: ['actual \\ predicted', ...ev.confusion_matrix.labels], rows: ev.confusion_matrix.matrix.map((r, i) => [ev.confusion_matrix!.labels[i], ...r]) }}>
            <ConfusionMatrix labels={ev.confusion_matrix.labels} matrix={ev.confusion_matrix.matrix} />
          </ChartFrame>
        )}
        {fi.length > 0 && (
          <ChartFrame title="Feature influence" caption={d.algorithm.includes('regression') || d.algorithm === 'logistic_regression' || d.algorithm === 'ridge' ? '|coefficient| on standardised inputs' : 'Impurity / permutation importance'} height={fi.length * 24 + 8}
            table={{ columns: ['Feature', 'Importance'], rows: fi.map((f) => [f.feature, num(f.importance, 5)]) }}>
            <RankBars data={fi} label="feature" value="importance" format={(v) => num(v, 3)} />
          </ChartFrame>
        )}
        {ev.details.training_history && ev.details.training_history.length > 0 && (
          <ChartFrame title="Training and validation loss by epoch" caption={`Early stopping kept epoch ${String(ev.details.best_epoch ?? '—')} of ${String(ev.details.epochs_run ?? ev.details.training_history.length)}`} height={220}
            table={{ columns: ['Epoch', 'Train loss', 'Validation loss'], rows: ev.details.training_history.map((h) => [h.epoch, num(h.train_loss, 4), num(h.val_loss, 4)]) }}>
            <LineSeries data={ev.details.training_history} x="epoch" series={[{ key: 'train_loss', label: 'Training loss' }, { key: 'val_loss', label: 'Validation loss' }]} />
          </ChartFrame>
        )}
        {ev.details.k_search && (
          <ChartFrame title="Silhouette by number of clusters" caption={ev.details.k_selection} height={200}
            table={{ columns: ['k', 'Silhouette', 'Smallest cluster', 'Eligible'], rows: ev.details.k_search.map((k) => [k.k, num(k.silhouette, 4), k.smallest_cluster_share !== undefined ? pct(k.smallest_cluster_share) : '—', k.eligible === false ? 'no' : 'yes']) }}>
            <ColumnChart data={ev.details.k_search.map((k) => ({ k: `k=${k.k}`, silhouette: k.silhouette, chosen: k.k === mt.k }))} x="k" y="silhouette" highlight={(r) => Boolean(r.chosen)} color={SERIES[0]} />
          </ChartFrame>
        )}
      </div>
      {ev.details.cluster_profiles && (
        <div className="overflow-x-auto">
          <SectionTitle aside={ev.details.log1p_columns?.length ? `log1p applied to ${ev.details.log1p_columns.join(', ')} before scaling` : undefined}>Cluster profiles</SectionTitle>
          <table className="ledger w-full text-[12.5px]">
            <thead><tr><th>Cluster</th><th className="!text-right">Size</th><th className="!text-right">Share</th>{Object.keys(ev.details.cluster_profiles[0]?.numeric_means ?? {}).map((k) => <th key={k} className="!text-right">mean {k}</th>)}</tr></thead>
            <tbody>{ev.details.cluster_profiles.map((c) => <tr key={c.cluster}><td>#{c.cluster}</td><td className="tnum text-right">{int(c.size)}</td><td className="tnum text-right">{c.share_pct}%</td>{Object.values(c.numeric_means).map((v, i) => <td key={i} className="tnum text-right">{num(v, 1)}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function Predict({ d }: { d: ModelDetail }) {
  const { can } = useAuth()
  const feats = useMemo(() => d.feature_schema.features ?? [], [d.feature_schema])
  const initial = useMemo(() => Object.fromEntries(feats.map((f) => [f.name, f.kind === 'numeric' ? String(f.median ?? '') : String(f.most_frequent ?? '')])), [feats])
  const [row, setRow] = useState<Record<string, string>>(initial)
  useEffect(() => { setRow(initial) }, [initial])
  const pred = useMutation({
    mutationFn: () => api<{ results: { prediction?: string | number; probabilities?: Record<string, number>; cluster?: number }[]; warnings: string[] }>(`/ml/models/${d.id}/predict`, {
      body: { rows: [Object.fromEntries(feats.map((f) => [f.name, f.kind === 'numeric' ? (row[f.name] === '' ? null : Number(row[f.name])) : row[f.name] || null]))] },
    }),
  })
  if (!can('write')) return null
  const r = pred.data?.results[0]
  return (
    <section aria-labelledby="predict" className="border-t border-rule pt-6">
      <SectionTitle id="predict" aside="Prefilled with training medians and most frequent values">Try a prediction</SectionTitle>
      <form onSubmit={(e) => { e.preventDefault(); pred.mutate() }} className="grid gap-x-4 gap-y-3 sm:grid-cols-3 lg:grid-cols-5">
        {feats.map((f) => (
          <Field key={f.name} label={f.name} hint={f.kind === 'numeric' ? `${num(f.min as number)} – ${num(f.max as number)}` : undefined}>
            {(p) => f.kind === 'numeric'
              ? <Input {...p} type="number" step="any" value={row[f.name] ?? ''} onChange={(e) => setRow({ ...row, [f.name]: e.target.value })} />
              : <Select {...p} value={row[f.name] ?? ''} onChange={(e) => setRow({ ...row, [f.name]: e.target.value })}>{((f.categories as string[]) ?? []).map((c) => <option key={c}>{c}</option>)}</Select>}
          </Field>
        ))}
        <div className="flex items-end"><Button type="submit" variant="primary" icon={<Play size={14} />} loading={pred.isPending}>Predict</Button></div>
      </form>
      {pred.error && <div className="mt-3"><Notice tone="bad">{errorMessage(pred.error)}</Notice></div>}
      {r && (
        <div className="mt-5 flex flex-wrap items-baseline gap-x-8 gap-y-3 rounded-[var(--radius-md)] bg-wash px-5 py-4">
          <div><div className="eyebrow">{d.task_type === 'clustering' ? 'Cluster' : 'Prediction'}</div><div className="display tnum text-[28px] text-ink">{r.cluster ?? (typeof r.prediction === 'number' ? num(r.prediction, 4) : r.prediction)}</div></div>
          {r.probabilities && Object.entries(r.probabilities).map(([k, v]) => <div key={k}><div className="eyebrow">P({k})</div><div className="tnum text-[18px] text-ink">{pct(v)}</div></div>)}
          {pred.data!.warnings.map((w, i) => <div key={i} className="w-full text-[12.5px] text-warn">{w}</div>)}
        </div>
      )}
    </section>
  )
}

function Lineage({ d }: { d: ModelDetail }) {
  return (
    <section aria-labelledby="lineage" className="border-t border-rule pt-6">
      <SectionTitle id="lineage">Registry record</SectionTitle>
      <dl className="grid gap-x-8 gap-y-3 text-[12.5px] sm:grid-cols-2 lg:grid-cols-3">
        {([
          ['Dataset', `#${d.dataset_id} v${d.dataset_version}`], ['Dataset SHA-256', d.dataset_sha256], ['Target', d.target_column ?? '—'],
          ['Random seed', String(d.random_seed)], ['Split', JSON.stringify(d.split_config)], ['Hyperparameters', JSON.stringify(d.hyperparameters)],
          ['Artifact SHA-256', d.artifact_sha256 ?? '—'], ['Artifact size', d.artifact_size ? `${int(d.artifact_size / 1024)} KB` : '—'], ['Code version', d.code_version ?? 'not a git checkout'],
          ['Preprocessing', Object.entries(d.preprocessing).map(([k, v]) => `${k}: ${((v as { steps?: string[] }).steps ?? [(v as { rule?: string }).rule]).join(' → ')}`).join('; ')],
          ['Dependencies', Object.entries(d.dependency_versions).map(([k, v]) => `${k} ${v}`).join(', ')], ['Created', date(d.created_at)],
        ] as [string, string][]).map(([k, v]) => (
          <div key={k} className="min-w-0"><dt className="eyebrow">{k}</dt><dd className="mt-0.5 break-all font-mono text-[11.5px] text-ink-2">{v}</dd></div>
        ))}
      </dl>
    </section>
  )
}

function TrainForm({ onStarted }: { onStarted: (id: number) => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const algos = useQuery({ queryKey: ['algorithms'], queryFn: () => api<Algorithms>('/ml/algorithms'), staleTime: Infinity })
  const [dsId, setDsId] = useState<number | null>(null)
  const [task, setTask] = useState<Task>('classification')
  const [target, setTarget] = useState('')
  const [features, setFeatures] = useState<string[]>([])
  const [chosen, setChosen] = useState<string[]>(['logistic_regression', 'random_forest'])
  const [testSize, setTestSize] = useState('0.2')
  const [seed, setSeed] = useState('42')
  const [name, setName] = useState('')
  const [positive, setPositive] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const prof = useQuery({ queryKey: ['profile', dsId], queryFn: () => api<ProfileCols>(`/datasets/${dsId}/profile`), enabled: !!dsId })
  useEffect(() => { if (!dsId && datasets.data?.length) setDsId(datasets.data[0].id) }, [datasets.data, dsId])
  useEffect(() => { setChosen(task === 'classification' ? ['logistic_regression', 'random_forest'] : task === 'regression' ? ['linear_regression', 'random_forest'] : ['kmeans']); setTarget('') }, [task])
  const cols = prof.data?.columns ?? []
  const train = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<Model[]>('/ml/train', { body }),
    onSuccess: (ms) => { qc.invalidateQueries({ queryKey: ['models'] }); toast({ tone: 'info', title: `Training ${ms.length} model${ms.length > 1 ? 's' : ''}`, body: 'They share one split so the comparison is fair.' }); onStarted(ms[0].id) },
    onError: (e) => setErrors({ form: errorMessage(e) }),
  })
  if (!can('write')) return <Notice tone="info">Training needs Analyst access.</Notice>
  if (datasets.isLoading || algos.isLoading) return <LoadingBlock rows={6} />
  if (!datasets.data?.length) return <EmptyState title="Upload a dataset first">Models are trained on a specific dataset version.</EmptyState>
  const submit = () => {
    const e: Record<string, string> = {}
    if (!dsId) e.dataset = 'Choose a dataset'
    if (task !== 'clustering' && !target) e.target = 'Choose the column to predict'
    if (!chosen.length) e.algorithms = 'Choose at least one algorithm'
    const ts = Number(testSize)
    if (task !== 'clustering' && !(ts >= 0.1 && ts <= 0.4)) e.test_size = 'Between 0.1 and 0.4'
    if (!/^\d+$/.test(seed)) e.seed = 'A whole number'
    if (name && !/^[A-Za-z0-9 _\-.]+$/.test(name)) e.name = 'Letters, digits, space, _ - . only'
    setErrors(e)
    if (Object.keys(e).length) return
    train.mutate({ dataset_id: dsId, task, target: task === 'clustering' ? null : target, features: features.length ? features : null, algorithms: chosen,
      test_size: ts, seed: Number(seed), name: name || null, positive_label: positive || null })
  }
  const available = algos.data?.[task] ?? {}
  return (
    <div className="grid gap-10 lg:grid-cols-[1.2fr_1fr]">
      <div className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Dataset" error={errors.dataset}>{(p) => <Select {...p} value={dsId ?? ''} onChange={(e) => { setDsId(Number(e.target.value)); setTarget(''); setFeatures([]) }}>
            {datasets.data.map((d) => <option key={d.id} value={d.id}>{d.name} v{d.version} · {int(d.row_count)} rows</option>)}</Select>}</Field>
          <Field label="Task">{(p) => <Select {...p} value={task} onChange={(e) => setTask(e.target.value as Task)}>
            <option value="classification">Classification</option><option value="regression">Regression</option><option value="clustering">Clustering (K-Means)</option></Select>}</Field>
        </div>
        {task !== 'clustering' && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Target column" error={errors.target}>{(p) => <Select {...p} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Choose…</option>
              {cols.filter((c) => task === 'regression' ? c.kind === 'numeric' : c.unique <= 50).map((c) => <option key={c.name} value={c.name}>{c.name} ({c.kind}, {c.unique} unique)</option>)}</Select>}</Field>
            {task === 'classification' && <Field label="Positive class" hint="Optional; for binary F1 / precision / recall">{(p) => <Input {...p} value={positive} onChange={(e) => setPositive(e.target.value)} placeholder="e.g. yes" />}</Field>}
          </div>
        )}
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Features <span className="font-normal text-ink-3">— none selected means all columns except the target</span></legend>
          <div className="flex max-h-40 flex-wrap gap-1.5 overflow-auto">
            {cols.filter((c) => c.name !== target).map((c) => {
              const on = features.includes(c.name)
              return <button key={c.name} type="button" aria-pressed={on} onClick={() => setFeatures(on ? features.filter((x) => x !== c.name) : [...features, c.name])}
                className={`rounded-[4px] border px-2 py-1 text-[12.5px] transition-colors duration-150 ${on ? 'border-petrol bg-petrol-wash text-petrol' : 'border-rule-strong bg-sheet text-ink-2 hover:border-ink-3'}`}>{c.name}</button>
            })}
          </div>
        </fieldset>
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Algorithms</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {Object.entries(available).map(([k, a]) => <Checkbox key={k} checked={chosen.includes(k)} onChange={(e) => setChosen(e.target.checked ? [...chosen, k] : chosen.filter((x) => x !== k))}
              label={<>{a.label} <span className="font-mono text-[11px] text-ink-3">{a.framework}</span></>} />)}
          </div>
          {errors.algorithms && <p className="mt-1 text-[12px] text-bad">{errors.algorithms}</p>}
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-3">
          {task !== 'clustering' && <Field label="Test share" error={errors.test_size}>{(p) => <Input {...p} type="number" step="0.05" min="0.1" max="0.4" value={testSize} onChange={(e) => setTestSize(e.target.value)} />}</Field>}
          <Field label="Random seed" error={errors.seed}>{(p) => <Input {...p} inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} />}</Field>
          <Field label="Name" hint="Optional" error={errors.name}>{(p) => <Input {...p} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />}</Field>
        </div>
        {errors.form && <Notice tone="bad" title="Training was not started">{errors.form}</Notice>}
        <Button variant="primary" icon={<Play size={15} />} loading={train.isPending} onClick={submit}>Train {chosen.length} model{chosen.length === 1 ? '' : 's'}</Button>
      </div>
      <aside className="space-y-4 text-[13.5px] text-ink-2">
        <SectionTitle>How models are evaluated</SectionTitle>
        <p>Supervised models share one stratified train/test split per run (same seed), so metrics are comparable. Preprocessing — median imputation and scaling for numbers, most-frequent imputation and one-hot encoding for categories — is fitted inside a scikit-learn <span className="font-mono text-[12px]">Pipeline</span> on training rows only.</p>
        <p>The PyTorch MLP holds out part of the training set for validation and stops early when validation loss stops improving.</p>
        <p>K-Means searches k by silhouette, ignoring solutions whose smallest cluster is under 2% of rows, and log-transforms heavily skewed non-negative features first.</p>
      </aside>
    </div>
  )
}
